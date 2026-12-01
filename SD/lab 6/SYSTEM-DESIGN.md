# SYSTEM-DESIGN: Personal Investment Dashboard

## 1. Problema și domeniul de aplicare

**Promisiunea produsului:** *Personal Investment Dashboard ajută investitorii individuali să își monitorizeze și să își analizeze investițiile, astfel încât să înțeleagă mai clar evoluția pieței și a propriilor liste de urmărire și să ia decizii informate.*

### Actori
* **Utilizator autentificat (investitor individual / trader):** Răsfoiește piața și acțiunile în tendințe, caută și filtrează instrumente, consultă detalii, prețuri recente și istoric EOD pe 5 ani, și își administrează lista privată (*Watchlist*).
* **Identity Provider (sistem extern):** Autentifică utilizatorii și emite token-uri JWT (`sub` utilizat ca identitate externă).
* **Market Data Provider (sistem extern):** Furnizează cotațiile de piață (cu marcaj temporal `provider_time`) și barele zilnice EOD pentru catalogul de acțiuni.

### Obiective incluse (*Goals*)
* Consultarea generală a pieței, lista de acțiuni în tendințe (*trending*), filtrare și căutare după nume sau simbol.
* Afișarea detaliilor acțiunilor, a celor mai recente prețuri acceptate (cu etichetare explicită a prospețimii) și a istoricului zilnic EOD pe până la 5 ani.
* Citirea, adăugarea și eliminarea acțiunilor din *Watchlist*-ul privat al utilizatorului autentificat.

### Obiective excluse (*Non-Goals*)
* Plasarea ordinelor de cumpărare/vânzare și integrarea cu brokeri.
* Gestionarea deținerilor (*Holdings*), calculul profitului/pierderii și raportarea fiscală.
* Streaming în timp real prin SSE/WebSockets și partajarea publică a listelor *Watchlist*.

### Constrângeri principale
* Catalog de **5.629 acțiuni SUA active**, cu istoric zilnic EOD pe **5 ani** (~1.260 bare per acțiune).
* Politică strictă de prospețime (*Bounded Staleness*): datele ≤ 16 min sunt `current`, între 16–30 min sunt `delayed`, iar peste 30 min sau lipsă sunt `unavailable` (nu se afișează niciodată `0` ca preț fals).
* Citirile utilizatorilor nu trebuie să apeleze direct furnizorul extern.

---

## 2. Cerințe funcționale

### `MUST`
* Sistemul **TREBUIE** să permită utilizatorului autentificat să listeze, să filtreze (sector, bursă, stare activă), să caute (nume/simbol) și să sorteze acțiunile (inclusiv `trending`).
* Sistemul **TREBUIE** să afișeze detaliile unei acțiuni, ultima cotație acceptată și starea derivată de prospețime (`current`, `delayed`, `unavailable`), păstrând `provider_time`.
* Sistemul **TREBUIE** să furnizeze istoricul zilnic EOD (OHLCV) pe ferestre de la `1m` până la `5y`.
* Sistemul **TREBUIE** să restricționeze citirea și modificarea unui `Watchlist` exclusiv la proprietarul identificat prin token-ul JWT (`owner_user_id`), aplicând garanția *Read-Your-Own-Writes*.
* Sistemul **TREBUIE** să sincronizeze datele de piață în fundal, separat de traseul de citire al clienților, și să respingă datele invalide de la furnizor fără a suprascrie cotațiile valide existente.

### `SHOULD`
* Sistemul **AR TREBUI** să servească citirile publice frecvente (cotații și istoric EOD) din cache-ul local L1 și din `Redis L2` pentru a menține latența scăzută și a proteja baza de date.
* Sistemul **AR TREBUI** să aplice *Stale-While-Revalidate* (SWR) pentru istoricul EOD (actual ≤ 1 h, învechit permis până la 24 h).

### `MUST NOT`
* Sistemul **NU TREBUIE** să apeleze `Market Data Provider` sincron în timpul unei cereri HTTP de la client.
* Sistemul **NU TREBUIE** să afișeze `0` sau date inventate atunci când o cotație este indisponibilă (`unavailable` → `price: null`).
* Sistemul **NU TREBUIE** să permită accesul la `Watchlist`-ul altui utilizator sau să accepte `userId` din corpul/parametrii cererii.

---

## 3. Cerințe de calitate și volum de lucru

| ID | Măsură și țintă | Condiție de funcționare | Ipoteze |
| :--- | :--- | :--- | :--- |
| **QR-1** | Latență citiri publice: `p50 ≤ 150 ms`, `p95 ≤ 500 ms` | Trafic de vârf **720 RPS** (600 RPS bază la 3.000 utilizatori + 20% marjă) | Cache hit ridicat în L1 (TTL 5s/60s) și Redis L2; replici de citire sănătoase |
| **QR-2** | Disponibilitate N−1 la nivel de aplicație și stocare publică | Căderea neplanificată a 1 instanță Dashboard sau a 1 replici de citire | 4 instanțe Dashboard (≥ 3 × 250 = 750 RPS) și 3 Read Replicas (≥ 2 × 400 = 800 RPS) |
| **QR-3** | Prospețime cotații (*Bounded Staleness*): ≤ 16 min `current`, 16–30 min `delayed`, > 30 min `unavailable` | Sincronizare periodică funcțională cu furnizorul | Timpul de referință este `provider_time`, nu `ingested_at` |
| **QR-4** | Consistență *Read-Your-Own-Writes* pe Watchlist | Utilizatorul adaugă/șterge o acțiune și reîncarcă imediat lista | Citirile și scrierile Watchlist merg pe `Write Leader` |
| **QR-5** | Limitare de frecvență (*Rate Limiting*): răspuns `429` cu header `Retry-After` | Client care depășește cota de cereri | Protejează capacitatea clusterului pentru restul utilizatorilor |

---

## 4. Arhitectura

### 4.1. System View (C4 Nivelul 1)

```mermaid
flowchart LR
    user["Utilizator autentificat"]
    idp["Identity Provider (Extern)"]
    pid["Personal Investment Dashboard"]
    provider["Market Data Provider (Extern)"]

    user -->|"Se autentifică (JWT)"| idp
    user -->|"Caută acțiuni, citește prețuri/istoric, gestionează Watchlist (HTTPS)"| pid
    pid -->|"Preia periodic cotații și bare EOD"| provider
```

### 4.2. Overview Container View (C4 Nivelul 2)

```mermaid
flowchart LR
    user["Utilizator autentificat"]
    provider["Market Data Provider"]

    subgraph pid["Personal Investment Dashboard"]
        web["Web App (SPA)"]
        lb["Load Balancer (L7)"]

        subgraph cluster["Dashboard Application (4 instanțe stateless + L1 cache)"]
            app1["Instance 1..4"]
        end

        redis["Redis L2 (Cache partajat)"]
        collector["Market Data Collector (Worker)"]

        subgraph db["Market Data Store (PostgreSQL)"]
            leader[("Write Leader")]
            replicas[("Read Replicas x3")]
            leader -->|"Replicare asincronă WAL"| replicas
        end

        web -->|"HTTPS /v1/..."| lb
        lb -->|"Least Connections"| cluster
        cluster -->|"Citiri/scrieri cache L2"| redis
        cluster -->|"Citiri publice (cotații, istoric)"| replicas
        cluster -->|"Citiri și scrieri Watchlist"| leader
        collector -->|"Scrieri atomice date piață & sync"| leader
        collector -->|"Invalidare / actualizare chei"| redis
    end

    user -->|"Folosește"| web
    collector -->|"Polling periodic + API Key"| provider
```

### 4.3. Responsabilitățile containerelor și starea persistentă

| Container | Responsabilitate |
| :--- | :--- |
| **Web App (SPA)** | Randează interfața, atașează token-ul Bearer, afișează stările `loading`, `empty`, `delayed`, `unavailable` și tratează `429` cu `Retry-After`. |
| **Load Balancer (L7)** | Termină TLS, verifică endpoint-ul `/ready` și distribuie cererile prin *Least Connections* către instanțele pregătite. |
| **Dashboard Application (x4)** | Serviciu HTTP stateless (`/v1/...`). Validează JWT, aplică regulile de acces pe Watchlist, calculează valorile derivate (`change`, `changePercent`, `freshness`) și folosește cache L1 local. |
| **Redis L2** | Cache partajat între instanțe pentru cotații (`stock:price:{ticker}`, TTL 60s) și istoric EOD (`stock:history:{ticker}:5y`, TTL 24h). |
| **Market Data Collector** | Worker independent care preia datele de la `Market Data Provider`, le validează, le scrie în `Write Leader` și invalidează `Redis L2`. |
| **Market Data Store** | `Write Leader` procesează scrierile de piață și operațiile Watchlist (inclusiv citirile Watchlist pentru *Read-Your-Own-Writes*). Cele 3 `Read Replicas` servesc citirile publice la *cache miss*. |

**Înregistrările care stabilesc starea sistemului (din Laboratorul 5):**
* `Stock` (date de referință ale celor 5.629 acțiuni), `LatestQuote` (ultima cotație acceptată + `provider_time`), `DailyPriceBar` (istoric EOD), `Watchlist` & `WatchlistItem` (starea privată a utilizatorului) și `MarketSyncRun` (progresul și starea sincronizării).

---

## 5. Flux principal și defecțiuni

**Călătoria utilizatorului:** *Deschide acțiunile în tendințe → deschide o acțiune → o adaugă în Watchlist.*

1. `Web App` trimite `GET /v1/stocks?sort=trending&limit=20` cu `Authorization: Bearer <JWT>`. `Dashboard Application` validează token-ul, citește din L1 / `Redis L2` / `Read Replicas`, derivă `freshness` și returnează lista (`200 OK`).
2. Utilizatorul selectează `NVDA`. `Web App` apelează în paralel `GET /v1/stocks/NVDA` și `GET /v1/stocks/NVDA/prices/daily?range=1y`.
3. Utilizatorul apasă *Add to Watchlist*. `Web App` trimite `POST /v1/watchlist/items` (`{"symbol": "NVDA"}`). `Dashboard Application` verifică existența acțiunii și inserează în `WatchlistItem` pe `Write Leader`.
* **Punctul de succes:** Commit-ul înregistrării `WatchlistItem` pe `Write Leader` și returnarea `201 Created` către client.

### Rezultatul vizibil utilizatorului la defecțiunea unei dependențe

| Dependență defectă | Efect în sistem | Rezultat vizibil utilizatorului |
| :--- | :--- | :--- |
| **Market Data Provider** (indisponibil / `429`) | `Market Data Collector` nu poate actualiza `LatestQuote`; datele existente rămân intacte. | După 16 min, prețurile apar marcate **`întârziate`** (`delayed`). După 30 min, apar **`indisponibile`** (`unavailable`, fără `0`). Watchlist-ul funcționează normal. |
| **Redis L2** (căzut) | `Dashboard Application` trece automat la `Read Replicas` la expirarea L1 (5s). | Aplicația rămâne funcțională; latența poate crește ușor, dar citirile continuă fără eroare. |
| **Write Leader** (indisponibil) | Scrierile și citirile Watchlist eșuează; citirile publice din L1/L2/`Read Replicas` continuă. | Navigarea pieței și graficele funcționează; acțiunile pe Watchlist afișează eroare temporară (`503`) cu opțiunea „Reîncearcă”. |

---

## 6. Soluții și decizie

| Criteriu | Opțiunea A: Monolit modular sincron (API + polling intern) | Opțiunea B: Serviciu API stateless + `Market Data Collector` separat + `Redis L2` + Replici *(Ales)* |
| :--- | :--- | :--- |
| **Cum produce rezultatul** | O singură aplicație servește HTTP și rulează job-uri de sincronizare în același proces. | `Dashboard Application` (x4) servește exclusiv API-ul din cache/replici; `Market Data Collector` sincronizează asincron cu furnizorul. |
| **Îndeplinirea QR-1..QR-5** | Greu de scalat la 4 instanțe fără a duplica polling-ul către furnizor (risc de `429` de la furnizor). | Îndeplinește QR-1 (720 RPS, `p95 ≤ 500 ms`) și QR-2 (N−1) fără a multiplica apelurile către furnizor. |
| **Beneficii** | O singură unitate de deploy, fără Redis sau worker separat. | Izolare totală față de căderile furnizorului; cheile API sunt izolate în collector; scalare independentă. |
| **Costuri / Riscuri** | Un vârf de sincronizare sau o blocare a furnizorului afectează memoria/CPU-ul cererilor HTTP. | Necesită operarea `Redis L2`, gestionarea replicării asincrone și rutarea Watchlist pe `Write Leader`. |

**Decizie:** Alegem **Opțiunea B**.  
* **Motivul decisiv:** Scalarea orizontală la 4 instanțe pentru 720 RPS nu trebuie să multiplice apelurile către `Market Data Provider`, iar căderea furnizorului nu trebuie să degradeze latența citirilor din Dashboard.  
* **Consecință negativă acceptată:** Complexitate operațională mai mare (invalidarea cache-ului `Redis L2` după sincronizare și necesitatea de a ruta citirile Watchlist pe `Write Leader` pentru a evita inconsistențele cauzate de lag-ul de replicare).

---

## 7. Riscuri și întrebări deschise

| Tip | Descriere | Responsabil | Acțiune următoare / Termen |
| :--- | :--- | :--- | :--- |
| **Risc** | Lag-ul de replicare WAL depășește fereastra normală și servește date ușor decalate pe `Read Replicas` după invalidarea `Redis L2`. | Inginer Backend / DBA | Monitorizare lag de replicare și citire de pe Leader doar la *cache miss* critic; verificare în testele de încărcare înainte de lansare. |
| **Risc** | Token-urile JWT compromise sau expirate nu sunt respinse uniform la L7 / aplicație. | Inginer Securitate | Verificare strictă a semnăturii, `exp` și `iss` în middleware înainte de orice handler; audit înainte de faza de producție. |
| **Întrebare deschisă** | Care este limita exactă de rată (*requests/min*) impusă de `Market Data Provider` pe planul comercial ales? | Responsabil Produs + Inginer Collector | Confirmare contractuală cu furnizorul **înainte de implementarea scheduler-ului din Collector**. |
| **Întrebare deschisă** | Ce politică de retenție se aplică pentru înregistrările vechi din `MarketSyncRun`? | Inginer Backend | Stabilirea unei ferestre de retenție (ex. 30 zile) **înainte de configurarea bazei de date în producție**. |
