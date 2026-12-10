# FEATURE-DESIGN: Moving a Task on the Active Sprint Board with Concurrency Control, Cache Invalidation, and Reliable Notifications

**Level:** Medium-level design (*Feature Design*)  
**Main Components:** `API Service`, `Write Leader (PostgreSQL)`, `Redis L2`, `Kafka`, and `Notification Worker`

---

## 1. Why This Feature Needs a Medium-Level Design

Moving or updating a task (`PATCH /v1/issues/{issueKey}`) looks like a simple database update, but it crosses multiple containers and has three correctness problems:
1. **Concurrent edits (Lost Updates):** Two team members can edit the same task at the same time; without a version check, the second request silently overwrites the first.
2. **Stale board cache:** After a task moves to `In Review`, anyone loading the board must not keep seeing the old column from `Redis L2`.
3. **Reliable notifications without duplicates:** If `API Service` crashes right after committing to PostgreSQL (before publishing to `Kafka`), the notification would be lost; if `Notification Worker` retries on a timeout, it could send the same Slack/Email twice.

---

## 2. Functional Requirements and Quality Targets

### Functional Requirements
* **`MUST`:** Every task update (`PATCH /v1/issues/{issueKey}`) **MUST** include the `version` currently held by the client; if the stored `version` does not match, the server **MUST** return `409 Conflict` with the latest task state.
* **`MUST`:** The `API Service` **MUST** save the `Issue` update, `TaskHistory` audit row, and `PendingEvent` record in a single database transaction on `Write Leader`.
* **`MUST`:** The `API Service` **MUST** invalidate the board cache key (`board:{boardId}:active`) in `Redis L2` after the transaction commits.
* **`MUST`:** `Notification Worker` **MUST** deduplicate incoming events by `event_id` so retries never send duplicate emails or Slack messages.
* **`MUST NOT`:** The `API Service` **MUST NOT** hold a pessimistic lock on a task while a user has it open in the browser.

### Quality Targets
* **FR-1 (Update latency):** `p95 ≤ 150 ms` for `PATCH /v1/issues/{issueKey}` at 100 RPS.
* **FR-2 (Zero lost events):** 100% of committed task updates are eventually published to `Kafka`, even if `API Service` crashes or `Kafka` is temporarily down.
* **FR-3 (Idempotent notifications):** At most **1 notification** sent per `event_id` to the external Email/Slack provider.

---

## 3. Architecture, Stored Records, and Correctness Rules

### 3.1. Component Interactions

```mermaid
flowchart LR
    client["Web App (SPA)"]
    api["API Service"]
    leader[("Write Leader (Issue + TaskHistory + PendingEvent + ProcessedEvent)")]
    redis["Redis L2 (Board Cache)"]
    kafka["Kafka (topic: task.updated)"]
    worker["Notification Worker"]
    ext["Email / Slack Provider"]

    client -->|"1. PATCH /v1/issues/CORE-42 (version=4)"| api
    api -->|"2. Single Transaction"| leader
    api -->|"3. DEL board:{boardId}:active"| redis
    api -->|"4. Publish TaskUpdated (event_id)"| kafka
    kafka --> worker
    worker -->|"5. Check/Insert ProcessedEvent"| leader
    worker -->|"6. Send message"| ext
```

### 3.2. Important Stored Records and Invariants

* **`Issue`:** `issue_id` (PK), `project_id`, `issue_key` (`CORE-42`), `sprint_id`, `status`, `assignee_id`, `version` (integer, starts at `1`).
* **`PendingEvent`:** `event_id` (PK, UUID), `event_type` (`TaskUpdated`), `payload_json`, `created_at`, `published_at` (`null` until published to Kafka).
* **`ProcessedEvent`:** `event_id` (PK), `processed_at` (used by `Notification Worker` to ignore duplicate deliveries).

**Correctness Rules:**
1. **Optimistic Concurrency Check:**
   `UPDATE issues SET status = :new_status, version = version + 1 WHERE issue_key = :key AND version = :expected_version`
   If `0` rows are updated, roll back and return `409 Conflict` with the current `Issue` row.
2. **Atomic Pending Publish:**
   `PendingEvent` is inserted in the **same transaction** as `Issue` and `TaskHistory`. If publishing to `Kafka` fails or the process crashes, a background retry loop reads rows where `published_at IS NULL` and publishes them with the same `event_id`.
3. **Idempotent Worker:**
   Before calling Email/Slack, `Notification Worker` checks/inserts `event_id` into `ProcessedEvent` (or records completion after send) so a Kafka retry after a crash does not send a second notification.

---

## 4. Normal Path and Failure & Recovery Paths

### 4.1. Normal Path (Valid `version`, Cache Invalidation, Async Notification)

```mermaid
sequenceDiagram
    participant U as Team Member (Browser)
    participant API as API Service
    participant DB as Write Leader
    participant R as Redis L2
    participant K as Kafka
    participant W as Notification Worker

    U->>API: PATCH /v1/issues/CORE-42 {status: "IN_REVIEW", version: 4}
    API->>DB: BEGIN
    API->>DB: UPDATE issues SET status='IN_REVIEW', version=5 WHERE issue_key='CORE-42' AND version=4
    DB-->>API: 1 row updated
    API->>DB: INSERT TaskHistory + INSERT PendingEvent (event_id='ev_123', published_at=NULL)
    API->>DB: COMMIT
    API->>R: DEL board:{boardId}:active
    API-->>U: 200 OK {issueKey: "CORE-42", status: "IN_REVIEW", version: 5}
    API->>K: Produce TaskUpdated (event_id='ev_123')
    API->>DB: UPDATE PendingEvent SET published_at=now() WHERE event_id='ev_123'
    K->>W: Consume TaskUpdated (ev_123)
    W->>DB: Check ProcessedEvent (ev_123) -> new
    W->>W: Send Email/Slack notification
    W->>DB: INSERT ProcessedEvent (ev_123) + commit Kafka offset
```

### 4.2. Failure Path 1: Concurrent Edit Conflict (`409 Conflict`)

```mermaid
sequenceDiagram
    participant U1 as User 1 (version=4)
    participant U2 as User 2 (version=4)
    participant API as API Service
    participant DB as Write Leader

    U1->>API: PATCH /v1/issues/CORE-42 {status: "IN_REVIEW", version: 4}
    API->>DB: UPDATE ... WHERE version=4 -> 1 row (version is now 5)
    API-->>U1: 200 OK (version=5)

    U2->>API: PATCH /v1/issues/CORE-42 {assigneeId: "usr_9", version: 4}
    API->>DB: UPDATE ... WHERE version=4 -> 0 rows updated
    API->>DB: SELECT current Issue (version=5, status="IN_REVIEW")
    API-->>U2: 409 Conflict {code: "VERSION_CONFLICT", currentIssue: {...}}
    Note over U2: Web App refreshes the card to version 5 and asks User 2 to confirm.
```

### 4.3. Failure Path 2: `API` Crash or `Kafka` Outage After Commit

* **What happens:** The DB transaction succeeds (`200 OK` is returned to the user), but `API Service` crashes before publishing `ev_123` to `Kafka` (or `Kafka` returns an error).
* **Recovery:** `PendingEvent` row `ev_123` still has `published_at IS NULL`. A background publisher job polls unpublished rows every few seconds, retries publishing `ev_123` to `Kafka` with the **same `event_id`**, and sets `published_at = now()` once Kafka acknowledges it.
* **Duplicate safety:** Even if `ev_123` is published twice during a retry, `Notification Worker` sees `ev_123` in `ProcessedEvent` and skips sending a duplicate message.

---

## 5. Comparing Two Viable Options and ADR

| Criterion | Option A: Pessimistic Lock in DB/Redis + Direct Notification Call | Option B: Optimistic Concurrency (`version`) + `PendingEvent` + `Kafka` Idempotent Worker *(Selected)* |
| :--- | :--- | :--- |
| **How it works** | Locks the task when a user opens it; sends Email/Slack synchronously inside `PATCH`. | Checks `version` on save (`409` on conflict); saves `PendingEvent` in the same transaction and delivers via `Kafka`. |
| **Meeting FR-1..FR-3** | Fails FR-1 when Email/Slack is slow; users get blocked by stale locks when someone closes a browser tab. | Meets FR-1 (`≤ 150 ms`), FR-2 (no lost events), and FR-3 (deduplication by `event_id`). |
| **Benefits** | No `PendingEvent` table or `Kafka` consumer needed. | No stuck locks; fast board updates; safe retries on crashes. |
| **Costs / Risks** | Poor collaboration experience and tight coupling to external notification availability. | Client UI must handle `409 Conflict`; requires `PendingEvent` and `ProcessedEvent` tables. |

### ADR: Use Optimistic Concurrency (`version`) and Saved `PendingEvent` for Task Updates

* **Context:** Multiple team members view and update tasks on the same sprint board, and notifications must be reliable without slowing down the board.
* **Decision:** Choose **Option B** (`version` check on `Issue` + `PendingEvent` saved in the same transaction + idempotent `Notification Worker` via `Kafka`).
* **Deciding reason:** Avoids stuck pessimistic locks and prevents external Email/Slack outages from breaking task updates on the board.
* **Negative consequence:** The frontend must handle `409 Conflict` responses gracefully, and we must maintain the `PendingEvent` and `ProcessedEvent` tables.

---

## 6. Risks and Open Questions

| Type | Description | Owner | Next Action / When Needed |
| :--- | :--- | :--- | :--- |
| **Risk** | `Redis L2` invalidation fails right after `Write Leader` commit, leaving old board state for up to 30 seconds. | Backend Engineer | Keep `Redis L2` TTL at 30s and return the updated `Issue` directly in the `PATCH` response so the acting user's UI updates immediately. |
| **Open Question** | Should `409 Conflict` always require the user to re-apply their change, or should the backend auto-merge non-overlapping fields (e.g., `status` vs. `assigneeId`)? | Product Owner + Backend | Decide **before building the `409` conflict dialog in the Web App**. |
| **Open Question** | How long should `ProcessedEvent` IDs be kept for deduplication? | Backend Engineer | Set retention (e.g., 7 days, matching Kafka topic retention) **before configuring the cleanup job**. |
