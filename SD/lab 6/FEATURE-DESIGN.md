# FEATURE-DESIGN: Colectarea datelor de piață cu validare, salvarea progresului și recuperare la repornire

## 1. De ce necesită această funcționalitate o proiectare la nivel mediu

Sincronizarea datelor de piață nu este un simplu script cron: `Market Data Collector` interacționează cu un sistem extern supus limitărilor de rată și erorilor (`Market Data Provider`), scrie în baza de date principală (`Write Leader`), coordonează invalidarea cache-ului partajat (`Redis L2`) și trebuie să garanteze că **datele invalide sau o cădere a procesului la mijlocul unui lot nu corup prețurile afișate utilizatorilor** și nu blochează reluarea după repornire.

---

## 2. Cerințe funcționale și ținte de calitate

### Cerințe funcționale
* **`MUST`:** Colectorul **TREBUIE** să preia cotațiile pentru cele 5.629 acțiuni active și barele zilnice EOD folosind credențialele API păstrate exclusiv pe server.
* **`MUST`:** Colectorul **TREBUIE** să valideze fiecare cotație primită înainte de salvare: `price > 0`, `previous_close > 0` (când există), `volume >= 0`, `provider_time` valid și nu mai vechi decât `provider_time` deja salvat în `LatestQuote`.
* **`MUST`:** Colectorul **TREBUIE** să înregistreze fiecare execuție în `MarketSyncRun` (`running` → `succeeded` / `failed`) și să se poată recupera automat dacă procesul este oprit brusc în timpul unei rulări.
* **`SHOULD`:** Colectorul **AR TREBUI** să invalideze sau să reîmprospăteze în `Redis L2` doar cheile acțiunilor ale căror cotații au fost efectiv actualizate.
* **`MUST NOT`:** Colectorul **NU TREBUIE** să suprascrie o cotație anterioară validă cu `0`, `null` sau cu date respinse la validare.

### Ținte de calitate
* **FR-1 (Timp de ciclu):** Sincronizarea completă a cotațiilor pentru 5.629 acțiuni se finalizează în cel mult **60 de secunde** (în loturi batch, încadrându-se confortabil în fereastra de 16 minute a politicii *Bounded Staleness*).
* **FR-2 (Recuperare la repornire):** La repornirea după un crash, colectorul detectează o rulare blocată și reia sincronizarea în cel mult **30 de secunde**, fără intervenție manuală.

---

## 3. Arhitectură, date stocate și reguli de corectitudine

### 3.1. Participanți și contracte

```mermaid
flowchart LR
    provider["Market Data Provider (Extern)"]
    collector["Market Data Collector"]
    leader[("Write Leader (PostgreSQL)")]
    redis["Redis L2"]

    collector -->|"1. GET quotes / EOD bars (API Key, timeout)"| provider
    collector -->|"2. Tranzacție: upsert LatestQuote + update MarketSyncRun"| leader
    collector -->|"3. DEL / SET stock:price:{ticker}"| redis
```

### 3.2. Date stocate și invariante de corectitudine

Din modelul definit în Laboratorul 5:
* **`MarketSyncRun`:** `sync_run_id`, `feed_type` (`quotes` | `daily_bars`), `status` (`running` | `succeeded` | `failed`), `started_at`, `finished_at`, `items_updated`, `error_message`.
* **`LatestQuote`:** `stock_id`, `price`, `previous_close`, `volume`, `provider_time`, `ingested_at`.
* **`DailyPriceBar`:** `(stock_id, trading_date)`, `open`, `high`, `low`, `close`, `volume`, `synced_at`.

**Reguli de corectitudine (Invariante):**
1. **Un singur ciclu activ per `feed_type`:** Nu pot rula simultan două sincronizări `running` pentru `quotes` (prevenit prin *lease* cu expirare, ex. 120s).
2. **Monotonicitate temporală:** Un `LatestQuote` se actualizează doar dacă `new.provider_time >= existing.provider_time` (previne regresia prețului din răspunsuri întârziate).
3. **Atomicitate per lot:** Scrierea lotului de cotații și actualizarea contorului `items_updated` în `MarketSyncRun` se fac în tranzacție pe `Write Leader`.

---

## 4. Fluxul normal și căile de defecțiune & recuperare

### 4.1. Fluxul normal (sincronizare reușită)

```mermaid
sequenceDiagram
    participant S as Scheduler (Collector)
    participant DB as Write Leader
    participant P as Market Data Provider
    participant R as Redis L2

    S->>DB: INSERT MarketSyncRun (status='running')
    loop Pentru fiecare lot (ex. 200 simboluri)
        S->>P: GET /quotes?symbols=...
        P-->>S: 200 OK (cotații + provider_time)
        S->>S: Validare (price > 0, provider_time valid)
        S->>DB: BEGIN -> UPSERT LatestQuote (doar valide) -> UPDATE items_updated -> COMMIT
        S->>R: DEL stock:price:{ticker} (cheile actualizate)
    end
    S->>DB: UPDATE MarketSyncRun (status='succeeded', finished_at=now)
```

### 4.2. Calea de defecțiune 1: Furnizorul eșuează (`429` / timeout) sau trimite date invalide

* Dacă `Market Data Provider` returnează `429 Too Many Requests` sau timeout: colectorul respectă `Retry-After` / *exponential backoff* (max 3 încercări). Dacă lotul eșuează în continuare, marchează `MarketSyncRun` ca `failed` cu `error_message`, **lăsând `LatestQuote` neschimbat**.
* Dacă furnizorul returnează o cotație cu `price <= 0` sau `provider_time` invalid pentru un simbol: acel simbol este respins și logat ca avertisment, fără a opri restul lotului și fără a suprascrie cotația validă anterioară.
* **Efect observabil:** `Dashboard Application` continuă să servească ultimele cotații acceptate, iar `freshness` trece automat în `delayed` ($>16\text{ min}$) și `unavailable` ($>30\text{ min}$) dacă furnizorul rămâne indisponibil.

### 4.3. Calea de defecțiune 2: Crash al procesului și recuperare la repornire

```mermaid
sequenceDiagram
    participant C as Collector (Repornit)
    participant DB as Write Leader

    Note over C,DB: Procesul anterior a căzut în mijlocul rulării (status='running')
    C->>DB: SELECT * FROM MarketSyncRun WHERE status='running'
    DB-->>C: Rulare blocată (started_at > lease_timeout 120s)
    C->>DB: UPDATE MarketSyncRun SET status='failed', error_message='Process crashed / lease expired', finished_at=now
    C->>DB: INSERT MarketSyncRun nou (status='running')
    Note over C: Reia sincronizarea loturilor de la capăt (UPSERT idempotent)
```

* Deoarece operația de `UPSERT LatestQuote` este **idempotentă** (protejată de regula `new.provider_time >= existing.provider_time`), reluarea loturilor după un crash nu produce duplicate și nu corupe starea salvată înainte de crash.

---

## 5. Compararea a două soluții viabile și ADR

| Criteriu | Opțiunea A: Collector unic cu scheduler intern și stare/lease în `MarketSyncRun` *(Ales)* | Opțiunea B: Coadă de mesaje (Kafka / RabbitMQ) cu task-uri per simbol și worker-i paraleli |
| :--- | :--- | :--- |
| **Cum funcționează** | Un singur proces Collector pornește periodic, împarte cele 5.629 simboluri în loturi (ex. 200/cerere) și salvează progresul în `MarketSyncRun`. | Un producer publică 5.629 mesaje (sau loturi) într-un topic; mai mulți worker-i consumă și scriu în DB. |
| **Îndeplinirea FR-1, FR-2** | 29 loturi × ~0.5s = ~15s per ciclu (≤ 60s). Recuperare simplă prin expirarea lease-ului din DB. | Execuție paralelă rapidă, dar necesită gestionarea consumer group-urilor, duplicatelor și a rate-limit-ului global către furnizor. |
| **Beneficii** | Zero infrastructură nouă (folosește `Write Leader` existent); ușor de depanat și operat. | Scalare orizontală ușoară dacă catalogul crește la sute de mii de instrumente. |
| **Costuri / Riscuri** | Un singur proces activ (necesită standby/restart automat la crash). | Complexitate operațională ridicată (broker de mesaje) și risc de a lovi simultan limita de rată a furnizorului din mai mulți worker-i. |

### ADR: Sincronizare prin Collector unic cu loturi și lease în `MarketSyncRun`

* **Context:** Catalogul are 5.629 acțiuni active, iar furnizorul extern permite interogarea în loturi (batch), impunând limite de rată pe cheie API.
* **Decizie:** Alegem **Opțiunea A** (Collector unic cu loturi și stare salvată în `MarketSyncRun` pe `Write Leader`).
* **Motivul decisiv:** Volumul de 5.629 simboluri se sincronizează în ~15–30 secunde într-un singur proces cu cereri batch, evitând complexitatea operării unui broker de mesaje și coordonarea distribuită a limitelor de rată ale furnizorului.
* **Consecință negativă:** Dacă produsul se extinde ulterior la >100.000 de instrumente globale, un singur proces nu va mai termina în fereastra de 60s și va fi necesară partiționarea (*sharding*) pe regiuni/burse sau migrarea la o coadă de sarcini.

---

## 6. Riscuri și întrebări deschise

| Tip | Descriere | Responsabil | Acțiune următoare / Termen |
| :--- | :--- | :--- | :--- |
| **Risc** | Un lot parțial eșuează în `Redis L2` (cheile nu se invalidează după commit-ul în DB). | Inginer Collector | Folosirea unui TTL scurt în `Redis L2` (60s pentru cotații) ca plasă de siguranță astfel încât datele vechi expiră automat; verificare în teste de integrare. |
| **Întrebare deschisă** | Câte simboluri per cerere acceptă endpoint-ul batch al `Market Data Provider` (50, 100 sau 200)? | Inginer Collector | Verificarea documentației furnizorului și ajustarea mărimii lotului **înainte de implementarea clientului HTTP**. |
| **Întrebare deschisă** | Cum este repornit Collector-ul în producție (Kubernetes Deployment / systemd)? | Inginer Platformă | Configurarea politicii de restart automat (`Restart: Always`) și a `lease_timeout` **înainte de primul deploy**. |
