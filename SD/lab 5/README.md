# Laboratorul 5: Modelează Dashboard-ul și definește-i API-ul

## 1. Modelul datelor

### 1.1. Entități necesare

1. **`User` (identitate externă):** Utilizatorul autentificat prin furnizorul extern de identitate (IdP). Nu are tabel local și nu necesită endpoint-uri de autentificare în acest serviciu; este referit prin `owner_user_id`.
2. **`Stock`:** Datele de referință ale unei acțiuni din catalogul monitorizat.
3. **`LatestQuote`:** Cea mai recentă cotație de piață acceptată de la furnizor pentru o acțiune (păstrează marcajul temporal al sursei).
4. **`DailyPriceBar`:** Bară zilnică EOD (*End-of-Day*, OHLCV) pentru analiza evoluției pe până la 5 ani (~1.260 bare per acțiune).
5. **`Watchlist`:** Lista privată de urmărire a unui utilizator autentificat.
6. **`WatchlistItem`:** Asocierea dintre o listă `Watchlist` și o acțiune `Stock` urmărită.
7. **`MarketSyncRun`:** Înregistrare internă de sincronizare utilizată de `Market Data Collector` (conform Laboratorului 3) pentru a urmări progresul, erorile și ultimul moment de sincronizare reușită.

---

### 1.2. Definiția entităților, câmpurilor și relațiilor

#### `Stock`
* **Scop:** Păstrează datele de referință ale instrumentelor financiare listate.
* **Identitate:** `stock_id` (identificator unic intern) și `symbol` (cheie de afaceri unică, ex. `NVDA`).
* **Relații:** Are cel mult un `LatestQuote` (1:0..1), mai multe `DailyPriceBar` (1:N) și poate apărea în mai multe `WatchlistItem` (1:N).

| Câmp | Sens | Exemplu | Regulă pentru valoarea lipsă |
| :--- | :--- | :--- | :--- |
| `stock_id` | Identificator intern stabil al acțiunii | `stk_01J9X1A2B3` | Obligatoriu (generat de sistem) |
| `symbol` | Simbolul bursier unic (majuscule) | `NVDA` | Obligatoriu |
| `name` | Denumirea oficială a companiei | `NVIDIA Corporation` | Obligatoriu |
| `exchange` | Bursa principală de listare | `NASDAQ` | Obligatoriu |
| `sector` | Sectorul GICS al companiei | `Technology` | Obligatoriu (`Unknown` dacă furnizorul nu îl oferă) |
| `industry` | Sub-industria specifică | `Semiconductors` | Opțional (`null` dacă lipsește la sursă) |
| `currency` | Moneda cotației (ISO 4217) | `USD` | Obligatoriu |
| `active` | Indică dacă acțiunea este urmărită activ în catalog | `true` | Obligatoriu (implicit `true`) |
| `updated_at` | Momentul ultimei actualizări a metadatelor (UTC) | `2026-11-18T08:00:00Z` | Obligatoriu |

#### `LatestQuote`
* **Scop:** Stochează ultima cotație validă acceptată de `Market Data Collector` pentru o acțiune.
* **Identitate:** `stock_id` (legătură 1:1 cu `Stock`).
* **Relații:** Aparține unui singur `Stock` (N:1 / 1:1).

| Câmp | Sens | Exemplu | Regulă pentru valoarea lipsă |
| :--- | :--- | :--- | :--- |
| `stock_id` | Referință către acțiunea cotată | `stk_01J9X1A2B3` | Obligatoriu |
| `price` | Ultimul preț de tranzacționare acceptat | `138.25` | Opțional (`null` înainte de prima sincronizare reușită; nu se folosește `0`) |
| `previous_close` | Prețul de închidere al sesiunii anterioare | `134.80` | Opțional (`null` dacă nu există sesiune anterioară) |
| `volume` | Volumul cumulat al sesiunii curente | `48210500` | Opțional (`null` dacă nu a fost raportat) |
| `provider_time` | Momentul observării cotației raportat de furnizor (UTC) | `2026-11-18T14:25:00Z` | Obligatoriu când `price` este prezent |
| `ingested_at` | Momentul salvării cotației în baza de date (UTC) | `2026-11-18T14:25:04Z` | Obligatoriu |

#### `DailyPriceBar`
* **Scop:** Stochează istoricul zilnic EOD (OHLCV) necesar graficelor pe 1 lună – 5 ani.
* **Identitate:** Perechea compusă `(stock_id, trading_date)`.
* **Relații:** Aparține unui singur `Stock` (N:1).

| Câmp | Sens | Exemplu | Regulă pentru valoarea lipsă |
| :--- | :--- | :--- | :--- |
| `stock_id` | Referință către acțiune | `stk_01J9X1A2B3` | Obligatoriu |
| `trading_date` | Data calendaristică a sesiunii de tranzacționare | `2026-11-17` | Obligatoriu |
| `open` | Prețul de deschidere al zilei | `135.10` | Obligatoriu |
| `high` | Prețul maxim al zilei | `139.00` | Obligatoriu |
| `low` | Prețul minim al zilei | `134.20` | Obligatoriu |
| `close` | Prețul de închidere al zilei | `138.25` | Obligatoriu |
| `volume` | Volumul total tranzacționat în ziua respectivă | `48210500` | Obligatoriu (`0` dacă bursa a fost deschisă fără tranzacții) |
| `synced_at` | Momentul ultimei sincronizări a barei (UTC) | `2026-11-18T02:15:00Z` | Obligatoriu |

#### `Watchlist`
* **Scop:** Containerul privat în care un utilizator își organizează acțiunile urmărite.
* **Identitate:** `watchlist_id`.
* **Relații:** Aparține unei identități externe `User` (`owner_user_id`, 1:1 în versiunea curentă) și conține zero sau mai multe `WatchlistItem` (1:N).

| Câmp | Sens | Exemplu | Regulă pentru valoarea lipsă |
| :--- | :--- | :--- | :--- |
| `watchlist_id` | Identificator unic al listei | `wl_01J9X7K9R2T4V` | Obligatoriu (generat de server) |
| `owner_user_id` | Identificatorul extern (`sub`) al utilizatorului proprietar | `usr_01J9X7K2M4P8Q` | Obligatoriu (extras din token-ul de autentificare) |
| `created_at` | Momentul creării listei (UTC) | `2026-11-10T09:12:00Z` | Obligatoriu |

#### `WatchlistItem`
* **Scop:** Reprezintă prezența unei acțiuni în lista privată a utilizatorului.
* **Identitate:** Perechea compusă `(watchlist_id, stock_id)`.
* **Relații:** Aparține unui `Watchlist` (N:1) și referă un `Stock` (N:1).

| Câmp | Sens | Exemplu | Regulă pentru valoarea lipsă |
| :--- | :--- | :--- | :--- |
| `watchlist_id` | Referință către lista privată | `wl_01J9X7K9R2T4V` | Obligatoriu |
| `stock_id` | Referință către acțiunea urmărită | `stk_01J9X1A2B3` | Obligatoriu |
| `added_at` | Momentul adăugării acțiunii în listă (UTC) | `2026-11-18T14:30:12Z` | Obligatoriu (setat de server) |

#### `MarketSyncRun` *(internă, pentru `Market Data Collector`)*
* **Scop:** Jurnalizează execuțiile de sincronizare cu furnizorul extern pentru reluare sigură și diagnostic.
* **Identitate:** `sync_run_id`.
* **Relații:** Entitate operațională independentă; nu este expusă clienților.

| Câmp | Sens | Exemplu | Regulă pentru valoarea lipsă |
| :--- | :--- | :--- | :--- |
| `sync_run_id` | Identificator unic al rulării | `sync_01J9X8Z001` | Obligatoriu |
| `feed_type` | Tipul fluxului (`quotes` sau `daily_bars`) | `quotes` | Obligatoriu |
| `status` | Starea rulării (`running`, `succeeded`, `failed`) | `succeeded` | Obligatoriu |
| `started_at` | Momentul pornirii sincronizării (UTC) | `2026-11-18T14:25:00Z` | Obligatoriu |
| `finished_at` | Momentul finalizării (UTC) | `2026-11-18T14:25:08Z` | Opțional (`null` cât timp `status = running`) |
| `items_updated` | Numărul de înregistrări actualizate | `5629` | Obligatoriu (`0` la pornire) |
| `error_message` | Motivul eșecului, dacă a apărut | `null` | Opțional (`null` la succes) |

---

### 1.3. Separarea informațiilor stocate de valorile derivate și ordonarea `trending`

| Valoare | Tip | Cum se calculează / regulă |
| :--- | :--- | :--- |
| `price`, `previous_close`, `volume`, `provider_time` | **Stocate** | Salvate de `Market Data Collector` în `LatestQuote`. |
| `change` | **Derivată** | `price - previous_close` (sau `null` dacă oricare lipsește). |
| `changePercent` | **Derivată** | `((price - previous_close) / previous_close) * 100` (sau `null`). |
| `freshness` (cotație) | **Derivată** | *Bounded Staleness* față de `now - provider_time`: $\le 16\text{ min}$ $\rightarrow$ `current`; $16\text{–}30\text{ min}$ $\rightarrow$ `delayed`; $> 30\text{ min}$ sau lipsă $\rightarrow$ `unavailable` (caz în care `price` devine `null`, niciodată `0`). |
| `freshness` (istoric EOD) | **Derivată** | *Stale-While-Revalidate* față de `now - max(synced_at)`: $\le 1\text{ h}$ $\rightarrow$ `current`; $1\text{–}24\text{ h}$ $\rightarrow$ `stale`; $> 24\text{ h}$ sau lipsă $\rightarrow$ `unavailable`. |
| `itemCount` | **Derivată** | Numărul de `WatchlistItem` aparținând `Watchlist`-ului curent. |
| **Ordonarea `trending`** | **Derivată** | Acțiunile active (`active = true`) cu cotație non-`unavailable`, ordonate descrescător după scorul de interes `|changePercent| * log10(volume + 1)`, cu departajare deterministă crescătoare după `symbol`. |

---

### 1.4. Diagrama Mermaid ER

```mermaid
erDiagram
    EXTERNAL_USER {
        string owner_user_id PK "Identitate externă (JWT sub)"
    }
    STOCK {
        string stock_id PK
        string symbol UK
        string name
        string exchange
        string sector
        string industry
        string currency
        boolean active
        datetime updated_at
    }
    LATEST_QUOTE {
        string stock_id PK,FK
        decimal price
        decimal previous_close
        integer volume
        datetime provider_time
        datetime ingested_at
    }
    DAILY_PRICE_BAR {
        string stock_id PK,FK
        date trading_date PK
        decimal open
        decimal high
        decimal low
        decimal close
        integer volume
        datetime synced_at
    }
    WATCHLIST {
        string watchlist_id PK
        string owner_user_id FK "Apartenență externă"
        datetime created_at
    }
    WATCHLIST_ITEM {
        string watchlist_id PK,FK
        string stock_id PK,FK
        datetime added_at
    }
    MARKET_SYNC_RUN {
        string sync_run_id PK
        string feed_type
        string status
        datetime started_at
        datetime finished_at
        integer items_updated
        string error_message
    }

    EXTERNAL_USER ||--o| WATCHLIST : "deține (1:0..1)"
    WATCHLIST ||--o{ WATCHLIST_ITEM : "conține (1:N)"
    STOCK ||--o{ WATCHLIST_ITEM : "referită în (1:N)"
    STOCK ||--o| LATEST_QUOTE : "are ultima cotație (1:0..1)"
    STOCK ||--o{ DAILY_PRICE_BAR : "are istoric zilnic (1:N)"
```

---

## 2. Endpoint-urile clientului și politicile API

*(Convenție: **camelCase** pentru toate câmpurile JSON din API.)*

### 2.1. Inventarul endpoint-urilor clientului

| Acțiunea produsului | Metodă și cale cu versiune | Parametri sau corp | Succes | Regulă de acces |
| :--- | :--- | :--- | :--- | :--- |
| Consultare piață, acțiuni în tendințe, filtrare și căutare după nume/simbol | `GET /v1/stocks` | Query: `q`, `sector`, `exchange`, `active`, `sort`, `limit`, `cursor` | `200 OK` | Utilizator autentificat (`BearerAuth`) |
| Detaliile unei acțiuni și cel mai recente preț acceptat | `GET /v1/stocks/{symbol}` | Path: `symbol` | `200 OK` | Utilizator autentificat (`BearerAuth`) |
| Istoricul zilnic al prețurilor (EOD) | `GET /v1/stocks/{symbol}/prices/daily` | Path: `symbol`; Query: `range`, `limit`, `cursor` | `200 OK` | Utilizator autentificat (`BearerAuth`) |
| Citirea propriului Watchlist privat | `GET /v1/watchlist` | Query: `limit`, `cursor` | `200 OK` | Proprietar derivat din token (`owner_user_id`) |
| Adăugarea unei acțiuni în Watchlist | `POST /v1/watchlist/items` | Body JSON: `{ "symbol": "NVDA" }` | `201 Created` | Proprietar derivat din token (`owner_user_id`) |
| Eliminarea unei acțiuni din Watchlist | `DELETE /v1/watchlist/items/{symbol}` | Path: `symbol` | `204 No Content` | Proprietar derivat din token (`owner_user_id`) |

---

### 2.2. Structura unică JSON pentru erori

Toate erorile (`400`, `401`, `404`, `409`, `429`, `500`) returnează aceeași structură JSON:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid query parameters.",
    "details": [
      {
        "field": "limit",
        "issue": "Input should be less than or equal to 100"
      }
    ]
  }
}
```

---

### 2.3. Specificația detaliată a operațiilor

#### 1) `GET /v1/stocks`
* **Parametri query:**
  * `q` (opțional, string, 1–64 caractere): căutare insensibilă la majuscule în `symbol` sau `name`.
  * `sector` (opțional, string, max 64): filtru exact pe sector.
  * `exchange` (opțional, string, max 16): filtru exact pe bursă (`NASDAQ`, `NYSE`).
  * `active` (opțional, boolean, implicit `true`).
  * `sort` (opțional, enum: `trending` | `symbol` | `changePercent`, implicit `trending`).
  * `limit` (opțional, integer, 1–100, implicit `20`).
  * `cursor` (opțional, string opac): token pentru pagina următoare.
* **Statusuri:** `200 OK`, `400 Bad Request`, `401 Unauthorized`, `429 Too Many Requests`.

**Exemplu 1 — Pagină filtrată (`GET /v1/stocks?sector=Technology&sort=trending&limit=1`):**
```json
{
  "items": [
    {
      "symbol": "NVDA",
      "name": "NVIDIA Corporation",
      "exchange": "NASDAQ",
      "sector": "Technology",
      "currency": "USD",
      "active": true,
      "quote": {
        "price": "138.25",
        "previousClose": "134.80",
        "change": "3.45",
        "changePercent": "2.56",
        "volume": 48210500,
        "providerTime": "2026-11-18T14:25:00Z",
        "freshness": "current"
      }
    }
  ],
  "nextCursor": "eyJzb3J0IjoidHJlbmRpbmciLCJvZmZzZXQiOjF9",
  "totalMatched": 42
}
```

**Exemplu 2 — Rezultat gol (`GET /v1/stocks?q=ZZZZNOTFOUND`):**
```json
{
  "items": [],
  "nextCursor": null,
  "totalMatched": 0
}
```

#### 2) `GET /v1/stocks/{symbol}`
* **Parametri path:** `symbol` (obligatoriu, regex `^[A-Za-z]{1,5}(\.[A-Za-z]{1,2})?$`).
* **Statusuri:** `200 OK`, `400 Bad Request`, `401 Unauthorized`, `404 Not Found` (`STOCK_NOT_FOUND`), `429 Too Many Requests`.
* **Exemplu răspuns `200 OK` (`GET /v1/stocks/NVDA`):**
```json
{
  "symbol": "NVDA",
  "name": "NVIDIA Corporation",
  "exchange": "NASDAQ",
  "sector": "Technology",
  "industry": "Semiconductors",
  "currency": "USD",
  "active": true,
  "quote": {
    "price": "138.25",
    "previousClose": "134.80",
    "change": "3.45",
    "changePercent": "2.56",
    "volume": 48210500,
    "providerTime": "2026-11-18T14:25:00Z",
    "freshness": "current"
  }
}
```

#### 3) `GET /v1/stocks/{symbol}/prices/daily`
* **Parametri:** `symbol` (path, obligatoriu); `range` (`1m` | `3m` | `6m` | `1y` | `5y`, implicit `1y`); `limit` (1–1260, implicit `252`); `cursor` (opțional).
* **Statusuri:** `200 OK`, `400 Bad Request`, `401 Unauthorized`, `404 Not Found`, `429 Too Many Requests`.
* **Exemplu răspuns `200 OK` (`GET /v1/stocks/NVDA/prices/daily?range=1y&limit=2`):**
```json
{
  "symbol": "NVDA",
  "range": "1y",
  "freshness": "current",
  "lastSyncedAt": "2026-11-18T14:00:00Z",
  "bars": [
    {
      "tradingDate": "2026-11-17",
      "open": "135.10",
      "high": "139.00",
      "low": "134.20",
      "close": "138.25",
      "volume": 48210500
    },
    {
      "tradingDate": "2026-11-14",
      "open": "133.50",
      "high": "135.40",
      "low": "132.90",
      "close": "134.80",
      "volume": 41020300
    }
  ],
  "nextCursor": "eyJkYXRlIjoiMjAyNi0xMS0xNCJ9"
}
```

#### 4) `GET /v1/watchlist`
* **Acces:** Proprietarul este extras exclusiv din `Authorization: Bearer <token>`. Returnează doar lista asociată acelui `owner_user_id` (citire de pe `Write Leader` pentru garanția *Read-Your-Own-Writes* din Laboratorul 4).
* **Parametri query:** `limit` (1–100, implicit `20`), `cursor` (opțional).
* **Statusuri:** `200 OK`, `400 Bad Request`, `401 Unauthorized`, `429 Too Many Requests`.
* **Exemplu răspuns `200 OK` (listă goală pentru un utilizator nou):**
```json
{
  "watchlistId": "wl_01J9X7K9R2T4V",
  "itemCount": 0,
  "items": [],
  "nextCursor": null
}
```

#### 5) `POST /v1/watchlist/items`
* **Corp cerere (`AddWatchlistItemRequest`):** exclude câmpurile controlate de server (`watchlistId`, `ownerUserId`, `addedAt`).
```json
{
  "symbol": "NVDA"
}
```
* **Statusuri:** `201 Created`, `400 Bad Request` (format simbol invalid), `401 Unauthorized`, `404 Not Found` (simbol inexistent), `409 Conflict` (`WATCHLIST_ITEM_EXISTS` dacă acțiunea este deja în listă), `429 Too Many Requests`.
* **Exemplu răspuns `201 Created`:**
```json
{
  "watchlistId": "wl_01J9X7K9R2T4V",
  "symbol": "NVDA",
  "addedAt": "2026-11-18T14:30:12Z"
}
```

#### 6) `DELETE /v1/watchlist/items/{symbol}`
* **Acces:** Șterge elementul doar dacă aparține listei utilizatorului autentificat; dacă nu există în lista lui, returnează `404 Not Found` (`WATCHLIST_ITEM_NOT_FOUND`), fără a dezvălui liste ale altor utilizatori.
* **Statusuri:** `204 No Content` (corp gol), `400 Bad Request`, `401 Unauthorized`, `404 Not Found`, `429 Too Many Requests`.

---

### 2.4. Politici API comune

1. **Versiunea API-ului și compatibilitate:**
   * Versiunea majoră este inclusă în cale: `/v1/...`.
   * *Schimbare compatibilă (rămâne în `/v1`):* adăugarea unui câmp opțional în răspuns (ex. `marketCap` în `StockDetailResponse`) sau a unui parametru de filtrare opțional cu valoare implicită care păstrează comportamentul anterior.
   * *Schimbare incompatibilă (necesită `/v2`):* redenumirea unui câmp public (ex. `changePercent` $\rightarrow$ `pctChange`), schimbarea tipului unui câmp sau transformarea unui parametru opțional în obligatoriu.
2. **Mecanismul de autentificare:**
   * Token JWT transmis în header-ul HTTP `Authorization: Bearer <token>`.
   * Gateway-ul / aplicația validează semnătura, expirarea și extrage `sub` ca `owner_user_id`. Cererile fără token sau cu token invalid primesc `401 Unauthorized`.
   * Nu se acceptă `userId` din query sau din corpul cererii; verificarea apartenenței se face pe server la fiecare citire sau modificare a Watchlist-ului.
3. **Paginare și limite de frecvență (`429`):**
   * Paginare prin cursor opac (`cursor` + `limit`), cu `limit` implicit `20` și maxim `100` (pentru `/prices/daily`, implicit `252`, maxim `1260`). Sfârșitul listei este indicat prin `nextCursor: null`. Clientul trebuie să păstreze aceiași parametri de filtrare și sortare când urmează `nextCursor`.
   * La depășirea limitei de cereri, serverul răspunde cu `429 Too Many Requests`, corpul `ErrorResponse` (`RATE_LIMIT_EXCEEDED`) și header-ul `Retry-After` (secunde). Clientul oprește cererile repetate, așteaptă cel puțin durata din `Retry-After` și aplică *exponential backoff* cu *jitter*.

---

### 2.5. Integrările interne ale `Market Data Collector`

`Market Data Collector` nu expune endpoint-uri pentru client și nici copiile din cache (`Redis L2` / `L1`) nu au endpoint-uri dedicate. Integrările sale sunt strict server-to-server / server-to-DB:
* **Integrare externă (`Market Data Provider`):** apeluri HTTP periodice autentificate cu cheia API păstrată pe server, cu respectarea limitelor de rată ale furnizorului, timeout-uri explicite și validarea datelor (respingerea prețurilor invalide sau negative).
* **Integrare internă (`Write Leader`):** scrierea atomică în `LatestQuote`, `DailyPriceBar` și actualizarea `MarketSyncRun`, urmată de invalidarea/reîmprospătarea cheilor afectate din `Redis L2` (conform Laboratorului 4).

---

## 3. Generarea și inspectarea OpenAPI

Definițiile sursă sunt implementate în **FastAPI** (Python) în folderul [`api/`](./api):

* [`api/main.py`](./api/main.py) — rutele `/v1/...`, modelele Pydantic v2, validările, schema de securitate `BearerAuth`, handler-ul unitar `400 ErrorResponse` (înlocuind `422`-ul implicit FastAPI) și exemplele OpenAPI. Handlers sunt marcați clar cu `# STUB`.
* [`api/requirements.txt`](./api/requirements.txt) — dependențele (`fastapi`, `pydantic`, `pyyaml`, `uvicorn`).
* [`api/export_openapi.py`](./api/export_openapi.py) — scriptul care exportă [`api/openapi.yaml`](./api/openapi.yaml) și [`api/openapi.json`](./api/openapi.json).

### Comanda de generare

```bash
cd "SD/lab 5/api"
uv run --with fastapi --with pyyaml python export_openapi.py
```

### Înregistrarea verificării documentului generat

La verificarea automată a fișierului `openapi.json` și a aplicației FastAPI cu `TestClient`:
* **Versiune OpenAPI:** `3.1.0`, schemă de securitate `BearerAuth` (`http` / `bearer`).
* **Rute verificate (6/6 corespund inventarului):**
  * `GET /v1/stocks` (`200`, `400`, `401`, `429`) — conține exemple explicite pentru `filteredTrendingPage` (pagină filtrată pe `Technology`) și `emptyResult` (listă goală `items: []`, `nextCursor: null`).
  * `GET /v1/stocks/{symbol}` (`200`, `400`, `401`, `404`, `429`).
  * `GET /v1/stocks/{symbol}/prices/daily` (`200`, `400`, `401`, `404`, `429`).
  * `GET /v1/watchlist` (`200`, `400`, `401`, `429`) — conține exemple pentru `populatedWatchlist` și `emptyWatchlist`.
  * `POST /v1/watchlist/items` (`201`, `400`, `401`, `404`, `409`, `429`).
  * `DELETE /v1/watchlist/items/{symbol}` (`204`, `400`, `401`, `404`, `429`).
* **Verificare eroare `400`:** apelul `GET /v1/stocks?limit=500` cu token Bearer valid returnează `400 Bad Request` cu structura `ErrorResponse` (`code: "VALIDATION_ERROR"`, `field: "limit"`). Apelul neautentificat returnează `401 Unauthorized`.

---

## 4. Parcurgerea fluxului clientului

**Flux:** `Open trending Stocks -> open one Stock for more market data -> add it to Watchlist`

**URL de bază:** `https://api.pid-dashboard.example.com`  
**Autentificare pe toate cererile:** `Authorization: Bearer eyJhbGciOiJSUzI1NiIs...`

### Pasul 1 — Deschide lista de acțiuni în tendințe (`Open trending Stocks`)

**Cerere:**
```http
GET /v1/stocks?sort=trending&limit=20 HTTP/1.1
Host: api.pid-dashboard.example.com
Authorization: Bearer eyJhbGciOiJSUzI1NiIs...
Accept: application/json
```

**Răspuns (`200 OK`):**
```json
{
  "items": [
    {
      "symbol": "NVDA",
      "name": "NVIDIA Corporation",
      "exchange": "NASDAQ",
      "sector": "Technology",
      "currency": "USD",
      "active": true,
      "quote": {
        "price": "138.25",
        "previousClose": "134.80",
        "change": "3.45",
        "changePercent": "2.56",
        "volume": 48210500,
        "providerTime": "2026-11-18T14:25:00Z",
        "freshness": "current"
      }
    }
  ],
  "nextCursor": "eyJzb3J0IjoidHJlbmRpbmciLCJvZmZzZXQiOjIwfQ==",
  "totalMatched": 5629
}
```

### Pasul 2 — Deschide o acțiune pentru detalii și istoric (`open one Stock for more market data`)

Ecranul de detaliu al acțiunii execută în paralel două cereri de date de piață: detaliul + ultima cotație și istoricul zilnic EOD.

**Cerere 2a (Detaliu acțiune și preț curent):**
```http
GET /v1/stocks/NVDA HTTP/1.1
Host: api.pid-dashboard.example.com
Authorization: Bearer eyJhbGciOiJSUzI1NiIs...
Accept: application/json
```

**Răspuns (`200 OK`):**
```json
{
  "symbol": "NVDA",
  "name": "NVIDIA Corporation",
  "exchange": "NASDAQ",
  "sector": "Technology",
  "industry": "Semiconductors",
  "currency": "USD",
  "active": true,
  "quote": {
    "price": "138.25",
    "previousClose": "134.80",
    "change": "3.45",
    "changePercent": "2.56",
    "volume": 48210500,
    "providerTime": "2026-11-18T14:25:00Z",
    "freshness": "current"
  }
}
```

**Cerere 2b (Istoricul zilnic al prețurilor pentru grafic):**
```http
GET /v1/stocks/NVDA/prices/daily?range=1y&limit=252 HTTP/1.1
Host: api.pid-dashboard.example.com
Authorization: Bearer eyJhbGciOiJSUzI1NiIs...
Accept: application/json
```

**Răspuns (`200 OK`):**
```json
{
  "symbol": "NVDA",
  "range": "1y",
  "freshness": "current",
  "lastSyncedAt": "2026-11-18T14:00:00Z",
  "bars": [
    {
      "tradingDate": "2026-11-17",
      "open": "135.10",
      "high": "139.00",
      "low": "134.20",
      "close": "138.25",
      "volume": 48210500
    }
  ],
  "nextCursor": null
}
```

### Pasul 3 — Adaugă acțiunea în Watchlist (`add it to Watchlist`)

**Cerere:**
```http
POST /v1/watchlist/items HTTP/1.1
Host: api.pid-dashboard.example.com
Authorization: Bearer eyJhbGciOiJSUzI1NiIs...
Content-Type: application/json

{
  "symbol": "NVDA"
}
```

**Răspuns (`201 Created`):**
```json
{
  "watchlistId": "wl_01J9X7K9R2T4V",
  "symbol": "NVDA",
  "addedAt": "2026-11-18T14:30:12Z"
}
```

---

### Stările UI-ului pe parcursul fluxului

| Stare UI | Comportament afișat utilizatorului |
| :--- | :--- |
| **La încărcare (*Loading*)** | Afișează *skeleton loaders* pentru tabelul de acțiuni în tendințe, zona de preț și graficul EOD; butonul „Add to Watchlist” este dezactivat (*spinner*) pe durata cererii `POST`. |
| **La succes (*Success*)** | Randează lista ordonată după `trending`, prețul curent cu variația (`+3.45 / +2.56%`), graficul zilnic și marchează butonul ca „In Watchlist”. Dacă `freshness = delayed`, afișează un indicator „Date întârziate (>16 min)”; dacă `freshness = unavailable`, afișează „Preț indisponibil” (fără `0`). |
| **Listă goală (*Empty*)** | Dacă `GET /v1/stocks` returnează `items: []`, afișează mesajul „Nu există acțiuni care să corespundă filtrelor curente” și buton de resetare a filtrelor. Dacă `bars: []`, graficul afișează „Istoric indisponibil pentru perioada aleasă”. |
| **La eșec (*Error*)** | **401:** redirecționează către re-autentificare. **404:** afișează „Acțiunea nu a fost găsită” și buton „Înapoi la piață”. **409 (la adăugare):** actualizează butonul la „Deja în Watchlist”. **429:** afișează notificare „Prea multe cereri, reîncercăm în X secunde” folosind `Retry-After`. **5xx / rețea:** afișează mesaj clar de eroare temporară cu buton „Reîncearcă”. |
