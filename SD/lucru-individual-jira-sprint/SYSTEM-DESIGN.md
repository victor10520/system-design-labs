# SYSTEM-DESIGN: Sprint Management System (Jira Clone)

**Level:** Whole-system design (*High-Level Design*)  
**Scope:** Project backlog, active sprint board, task updates, and team notifications.

---

## 1. Problem and Scope

**Product promise:** *The Sprint Management System helps software teams plan sprints, track tasks on a shared board, and see accurate progress without losing updates when multiple team members work at the same time.*

### Actors
* **Team Member (Developer / QA):** Views the active sprint board, picks up tasks, moves task status, and adds comments.
* **Product Owner / Scrum Master:** Manages the project backlog, creates, starts, and closes sprints.
* **Identity Provider (External):** Authenticates users and issues JWT tokens (`sub` identifies the user).
* **Notification Provider (External Email / Slack):** Delivers notifications to users when tasks are assigned or moved.

### Goals
* Manage projects, backlog tasks (`Issue` with a unique key like `CORE-42`), and sprints (`Sprint`).
* View the active sprint board with workflow columns (`To Do → In Progress → In Review → Done`).
* Move tasks between columns with ownership/membership checks and conflict detection when two users edit the same task.
* Add comments to tasks and upload/download file attachments (via Object Storage).
* Complete a sprint and move unfinished tasks back to the backlog or to the next planned sprint.
* Send reliable asynchronous notifications on task assignments and status changes.

### Non-Goals
* Git repository hosting, code reviews, or CI/CD pipelines.
* Rich wiki pages, time-tracking/billing, or video calls.
* Real-time collaborative text editing inside task descriptions.

### Main Constraints
* **At most one active sprint** per project board at a time.
* **No silent lost updates:** if two users update the same task concurrently, the second write must not silently overwrite the first.
* **Read-heavy workload:** reading the board and task details happens ~20× more often than updating tasks.

---

## 2. Functional Requirements

### `MUST`
* The system **MUST** assign each new task a unique sequential key per project (e.g., `CORE-42`) with no duplicates under concurrent creation.
* The system **MUST** enforce valid status transitions (`To Do → In Progress → In Review → Done`) and allow at most one `active` sprint per board.
* The system **MUST** detect concurrent edits on the same task using a `version` check and return `409 Conflict` if the task was modified by someone else.
* The system **MUST** verify that the authenticated user is a member of the project before any read or write.
* The system **MUST** record an audit entry (`TaskHistory`) for every status, assignee, or sprint change.
* The system **MUST** store attachment binary files in `Object Storage` (not inside PostgreSQL) and enforce file size and type limits.

### `SHOULD`
* The system **SHOULD** serve active sprint board reads from `Redis L2` cache to keep board load times fast and reduce load on the database.
* The system **SHOULD** move unfinished tasks atomically when a sprint is completed.

### `MUST NOT`
* The system **MUST NOT** block or fail a task update on the board if the external Email/Slack Notification Provider is slow or down.
* The system **MUST NOT** allow modifying or deleting a `closed` sprint.
* The system **MUST NOT** send duplicate notifications when a background worker retries a failed delivery.

---

## 3. Quality Targets and Workload

### Workload Estimates
* **Users:** 50,000 daily active users (DAU) across 5,000 teams.
* **Board & task reads:** ~2,000 RPS peak (morning stand-up hours).
* **Task & sprint writes:** ~100 RPS peak (20:1 read-to-write ratio).
* **Storage:** ~500 GB/year for tasks, comments, and history.

| ID | Measure and Target | Operating Condition | Assumptions |
| :--- | :--- | :--- | :--- |
| **QR-1** | Board read latency: `p50 ≤ 80 ms`, `p95 ≤ 250 ms` | Peak load of **2,000 RPS** | Cache hit rate ≥ 80% in `Redis L2` (TTL 30s + invalidation on write) |
| **QR-2** | Task update latency: `p95 ≤ 150 ms` | Peak load of **100 RPS** | Single transaction on `Write Leader` (no synchronous external calls) |
| **QR-3** | N−1 availability for API and public/team reads | 1 `API Service` instance or 1 `Read Replica` fails | 3 stateless `API Service` instances (1,000 RPS each) + 2 `Read Replicas` |
| **QR-4** | Data correctness: **0 duplicate keys** (`CORE-42`) and **0 silent lost updates** | Concurrent writes on the same project or task | Atomic sequence counter per project + `version` check on `UPDATE` |
| **QR-5** | Notification delivery: delivered within **≤ 10 seconds** for 95% of updates | Normal Kafka and Notification Provider operation | Asynchronous processing via `Kafka` + `Notification Worker` |

---

## 4. Architecture

### 4.1. System View (C4 Level 1)

```mermaid
flowchart LR
    member["Team Member (Dev / QA)"]
    po["Product Owner / Scrum Master"]
    idp["Identity Provider (External)"]
    sys["Sprint Management System"]
    notif["Email / Slack Provider (External)"]

    member -->|"Authenticates (JWT)"| idp
    po -->|"Authenticates (JWT)"| idp
    member -->|"Views board, updates tasks, comments (HTTPS)"| sys
    po -->|"Manages backlog, starts/closes sprints (HTTPS)"| sys
    sys -->|"Sends async notifications"| notif
```

### 4.2. Overview Container View (C4 Level 2)

```mermaid
flowchart LR
    user["Authenticated User"]
    notifExt["Email / Slack Provider"]

    subgraph sys["Sprint Management System"]
        web["Web App (SPA)"]
        lb["Load Balancer (L7)"]
        api["API Service (3 stateless instances)"]
        redis["Redis L2 (Board Cache)"]
        kafka["Kafka (Task Events)"]
        worker["Notification Worker"]

        subgraph db["Project & Task Store (PostgreSQL)"]
            leader[("Write Leader")]
            replicas[("Read Replicas x2")]
            leader -->|"Async WAL replication"| replicas
        end

        objStore[("Object Storage (Attachments)")]

        web -->|"HTTPS /v1/..."| lb
        web -->|"Upload/Download via presigned URL"| objStore
        lb -->|"Least Connections"| api
        api -->|"Reads cached board"| redis
        api -->|"Reads on cache miss"| replicas
        api -->|"Writes tasks, comments, metadata, pending events"| leader
        api -->|"Invalidates board cache"| redis
        api -->|"Publishes TaskUpdated"| kafka
        kafka --> worker
        worker -->|"Checks/saves ProcessedEvent"| leader
    end

    user -->|"Uses"| web
    worker -->|"Sends email / Slack message"| notifExt
```

### 4.3. Container Responsibilities and Important State

| Container | Responsibility |
| :--- | :--- |
| **Web App (SPA)** | Renders the sprint board and backlog, sends JWT Bearer tokens, and handles `409 Conflict` by refreshing the task. |
| **Load Balancer (L7)** | Terminates TLS, checks `/ready`, and distributes requests across healthy `API Service` instances. |
| **API Service (x3)** | Validates JWT and project membership, enforces workflow & `version` rules, writes to `Write Leader`, invalidates `Redis L2`, and publishes events to `Kafka`. |
| **Redis L2** | Caches the active sprint board JSON (`board:{boardId}:active`, short TTL 30s) to absorb the 2,000 RPS read traffic. |
| **Project & Task Store** | `Write Leader` handles all writes (and *Read-Your-Own-Writes* after a mutation); `Read Replicas` handle read cache misses. |
| **Object Storage** | Stores attachment binary files (images, logs, PDFs); `Web App` uploads and downloads directly using short-lived presigned URLs issued by `API Service`. |
| **Kafka + Notification Worker** | Decouples slow Email/Slack calls from the user's HTTP request and ensures safe retries without duplicate notifications. |

**Records that settle important state:**
* **`Project` & `ProjectMember`:** project settings, atomic `next_issue_number`, and user roles (`admin`, `member`).
* **`Sprint`:** `sprint_id`, `board_id`, `status` (`planned` | `active` | `closed`).
* **`Issue`, `Comment` & `Attachment`:** `issue_id`, `issue_key` (`CORE-42`), `version`, comments, and attachment metadata (`storage_key`, `size_bytes`, `status`).
* **`TaskHistory` & `PendingEvent`:** immutable audit trail and pending Kafka publish records saved in the same transaction.

---

## 5. Main Flow and Failures

**User journey:** *Team Member opens the active sprint board → moves a task from `In Progress` to `In Review` → assignee receives a notification asynchronously.*

1. `Web App` calls `GET /v1/boards/{boardId}/active-sprint`. `API Service` checks `Redis L2` (falls back to `Read Replicas` on cache miss) and returns `200 OK`.
2. Team Member drags `CORE-42` to `In Review`. `Web App` sends `PATCH /v1/issues/CORE-42` with `{"status": "IN_REVIEW", "version": 4}`.
3. `API Service` runs a transaction on `Write Leader`: checks `version = 4`, updates `status = 'IN_REVIEW'`, sets `version = 5`, inserts `TaskHistory` and `PendingEvent`, commits, invalidates `Redis L2`, and returns `200 OK`.
4. `API Service` (or background relay) publishes `TaskUpdated` to `Kafka`; `Notification Worker` consumes it and sends the notification to the assignee.
* **Success point:** Transaction commit on `Write Leader` (`Issue` + `TaskHistory` + `PendingEvent`) and `200 OK` returned to the client.

### User-Visible Result of Dependency Failures

| Failed Dependency | System Effect | User-Visible Result |
| :--- | :--- | :--- |
| **Email / Slack Provider** (down / slow) | `Notification Worker` retries with backoff; `API Service` is completely unaffected. | Task move succeeds immediately (`200 OK`); notification arrives later when the provider recovers. |
| **Kafka** (unavailable) | `PendingEvent` stays saved in `Write Leader` and is retried once `Kafka` recovers. | Board reads and task moves continue working normally (`200 OK`); notifications are delayed. |
| **Redis L2** (down) | `API Service` falls back to `Read Replicas`. | Board still loads and updates work; read latency increases slightly but no errors appear. |
| **Write Leader** (down) | Writes (`POST`/`PATCH`) fail with `503 Service Unavailable`. | Users can still view the board from `Redis L2` / `Read Replicas` (read-only), with a retry message on edits. |

---

## 6. Solutions and Decision

| Criterion | Option A: Synchronous Monolith (DB reads + direct Email/Slack calls in HTTP request) | Option B: Stateless API + `Redis L2` + `Write Leader / Replicas` + `Kafka` Async Notifications *(Selected)* |
| :--- | :--- | :--- |
| **How it works** | Every board load queries the single DB; `PATCH /issues` updates the DB and calls Slack/Email before returning `200 OK`. | `Redis L2` + `Read Replicas` serve the 2,000 RPS board reads; `Kafka` + `Notification Worker` handle Email/Slack asynchronously. |
| **Meeting QR-1..QR-5** | Fails QR-1 (single DB overloaded at 2,000 RPS) and QR-2 (slow Email/Slack API pushes `PATCH` latency > 1s). | Meets QR-1 (`p95 ≤ 250 ms`), QR-2 (`p95 ≤ 150 ms`), and QR-3 (N−1 redundancy). |
| **Benefits** | Very simple deployment; no `Redis` or `Kafka` to operate. | Board updates stay fast and reliable even if Email/Slack is down; read and write paths scale independently. |
| **Costs / Risks** | External notification outage breaks or stalls task updates on the board. | More moving parts (`Redis`, `Kafka`, `PendingEvent` cleanup) and brief cache staleness if invalidation fails. |

**Decision:** Select **Option B**.  
* **Deciding reason:** User actions on the sprint board (`PATCH /v1/issues`) must remain fast (`≤ 150 ms`) and must never fail because an external notification service (Email/Slack) is slow or unavailable.  
* **Negative consequence:** Higher operational complexity (running `Redis L2` and `Kafka`) and eventual consistency for notifications (delivered a few seconds after the task update).

---

## 7. Risks and Open Questions

| Type | Description | Owner | Next Action / When Needed |
| :--- | :--- | :--- | :--- |
| **Risk** | Cache invalidation in `Redis L2` fails after a `Write Leader` commit, showing stale status on the board. | Backend Engineer | Keep a short `Redis L2` TTL (30s) as a safety net and read from `Write Leader` for the user's own immediate refresh; verify in integration tests. |
| **Risk** | `PendingEvent` table grows if `Kafka` is down for several hours. | Backend / DBA | Add monitoring alert on unpublished event count and a retention job to delete published rows after 7 days. |
| **Open Question** | Are workflow columns (`To Do`, `In Progress`, `In Review`, `Done`) fixed for all projects in v1, or customizable per team? | Product Owner | Must be decided **before implementing the status transition validator in `API Service`**. |
| **Open Question** | How long should `TaskHistory` audit records be retained for closed projects? | Platform Engineer | Decide retention policy **before production database setup**. |

---

## 8. Data Model

### 8.1. Entities

1. **`User` (external identity):** Authenticated team member from the external Identity Provider (`sub` claim in JWT). No local `User` table or authentication endpoints are needed.
2. **`Project`:** A team workspace that groups sprints and issues and tracks the sequential issue counter (`next_issue_number`).
3. **`ProjectMember`:** Membership link between an external `User` and a `Project`, with a role (`admin`, `member`).
4. **`Sprint`:** A time-boxed iteration on a project's board (`planned`, `active`, `closed`).
5. **`Issue`:** A work item (`CORE-42`) belonging to a project, optionally assigned to a sprint (or `null` when in the backlog).
6. **`TaskHistory`:** Immutable audit record of changes to an issue (status, assignee, sprint).
7. **`Comment`:** User discussion entry attached to an issue.
8. **`Attachment`:** Metadata for a file uploaded to `Object Storage` and linked to an issue.
9. **`PendingEvent` & `ProcessedEvent`:** Internal records used for reliable asynchronous `Kafka` publishing and idempotent deduplication in `Notification Worker`.

### 8.2. Entity Definitions, Fields, and Relationships

*(Conventions: **snake_case** for stored fields, **camelCase** for API fields, direct boolean names such as `active`, logical field meanings without SQL types or indexes.)*

#### `Project`
* **Purpose:** Groups tasks and sprints for a team and owns the sequential issue key counter.
* **Identity:** `project_id` (internal ID) and `project_key` (unique uppercase code, e.g., `CORE`).
* **Relationships:** Has many `ProjectMember` (1:N), `Sprint` (1:N), and `Issue` (1:N).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `project_id` | Stable internal project identifier | `prj_01J9X1A2B3` | Required (server-generated) |
| `project_key` | Unique uppercase prefix for issue keys | `CORE` | Required |
| `name` | Human-readable project name | `Core Platform` | Required |
| `next_issue_number` | Atomic counter for generating `CORE-N` keys | `43` | Required (starts at `1`) |
| `active` | Whether the project is active (not archived) | `true` | Required (default `true`) |
| `created_at` | Project creation timestamp (UTC) | `2026-10-01T09:00:00Z` | Required |

#### `ProjectMember`
* **Purpose:** Controls which external users can read or modify a project's board, sprints, and issues.
* **Identity:** Composite `(project_id, user_id)`.
* **Relationships:** Belongs to one `Project` (N:1) and references an external `User` (`user_id`).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `project_id` | Reference to the project | `prj_01J9X1A2B3` | Required |
| `user_id` | External user ID (`sub` from JWT) | `usr_01J9X7K2M4P8Q` | Required |
| `role` | Access role (`admin` or `member`) | `member` | Required |
| `joined_at` | Timestamp when user joined the project (UTC) | `2026-10-01T09:05:00Z` | Required |

#### `Sprint`
* **Purpose:** Represents a planned, active, or closed sprint on a project.
* **Identity:** `sprint_id`.
* **Relationships:** Belongs to one `Project` (N:1) and contains zero or more `Issue` records (1:N).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `sprint_id` | Unique sprint identifier | `spr_01J9X8Z001` | Required (server-generated) |
| `project_id` | Owning project | `prj_01J9X1A2B3` | Required |
| `name` | Sprint label | `Sprint 14` | Required |
| `status` | Lifecycle state (`planned`, `active`, `closed`) | `active` | Required (default `planned`) |
| `start_date` | Planned or actual start date | `2026-12-01` | Optional (`null` while `planned`) |
| `end_date` | Planned or actual end date | `2026-12-14` | Optional (`null` while `planned`) |

#### `Issue`
* **Purpose:** Represents a single task/bug/story tracked on the backlog or sprint board.
* **Identity:** `issue_id` (internal) and `issue_key` (unique human key, e.g., `CORE-42`).
* **Relationships:** Belongs to one `Project` (N:1), optionally belongs to one `Sprint` (N:0..1), and has many `TaskHistory` entries (1:N).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `issue_id` | Stable internal issue identifier | `iss_01J9X9M112` | Required (server-generated) |
| `project_id` | Owning project | `prj_01J9X1A2B3` | Required |
| `issue_key` | Unique key generated from `project_key` + counter | `CORE-42` | Required (server-generated) |
| `sprint_id` | Assigned sprint, or `null` if in backlog | `spr_01J9X8Z001` | Optional (`null` = backlog) |
| `issue_type` | Work item category (`TASK`, `BUG`, `STORY`) | `BUG` | Required (default `TASK`) |
| `title` | Short summary of the task | `Add Redis cache for board` | Required |
| `description` | Detailed task description | `Cache active sprint for 30s` | Optional (`null` if omitted) |
| `status` | Workflow column (`TO_DO`, `IN_PROGRESS`, `IN_REVIEW`, `DONE`) | `IN_PROGRESS` | Required (default `TO_DO`) |
| `priority` | Task priority (`LOW`, `MEDIUM`, `HIGH`) | `HIGH` | Required (default `MEDIUM`) |
| `assignee_id` | External `user_id` of the assigned member | `usr_01J9X7K2M4P8Q` | Optional (`null` if unassigned) |
| `reporter_id` | External `user_id` of the creator | `usr_01J9X7K2M4P8Q` | Required (from JWT) |
| `version` | Optimistic concurrency version counter | `4` | Required (starts at `1`) |
| `updated_at` | Last modification timestamp (UTC) | `2026-12-10T09:15:00Z` | Required |

#### `TaskHistory`
* **Purpose:** Immutable audit log of field changes on an issue.
* **Identity:** `history_id`.
* **Relationships:** Belongs to one `Issue` (N:1).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `history_id` | Unique audit entry ID | `hst_01J9XA001` | Required |
| `issue_id` | Target issue | `iss_01J9X9M112` | Required |
| `changed_by` | External `user_id` who made the change | `usr_01J9X7K2M4P8Q` | Required (from JWT) |
| `field_name` | Name of the changed field (`status`, `assignee_id`, `sprint_id`) | `status` | Required |
| `old_value` | Previous value as text | `IN_PROGRESS` | Optional (`null` if previously unset) |
| `new_value` | New value as text | `IN_REVIEW` | Optional (`null` if cleared) |
| `changed_at` | Timestamp of the change (UTC) | `2026-12-10T09:15:00Z` | Required |

#### `Comment`
* **Purpose:** Stores discussion comments written by team members on an issue.
* **Identity:** `comment_id`.
* **Relationships:** Belongs to one `Issue` (N:1) and references an external `User` (`author_id`).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `comment_id` | Unique comment identifier | `cmt_01J9XB001` | Required (server-generated) |
| `issue_id` | Target issue | `iss_01J9X9M112` | Required |
| `author_id` | External `user_id` of the comment author | `usr_01J9X7K2M4P8Q` | Required (from JWT) |
| `body` | Comment text (1–5,000 chars) | `Tested on staging, looks good.` | Required |
| `created_at` | Creation timestamp (UTC) | `2026-12-10T10:15:00Z` | Required |
| `updated_at` | Last edit timestamp (UTC) | `2026-12-10T10:15:00Z` | Required |

#### `Attachment`
* **Purpose:** Stores file metadata for attachments whose binary content lives in `Object Storage`. An attachment belongs to an `Issue` and may optionally be linked to a specific `Comment`.
* **Identity:** `attachment_id`.
* **Relationships:** Belongs to one `Issue` (N:1), optionally belongs to one `Comment` (N:0..1), and references an external `User` (`uploaded_by`).

| Field | Meaning | Example | Missing-value rule |
| :--- | :--- | :--- | :--- |
| `attachment_id` | Unique attachment identifier | `att_01J9XC001` | Required (server-generated) |
| `issue_id` | Target issue | `iss_01J9X9M112` | Required |
| `comment_id` | Optional comment the file was attached to | `cmt_01J9XB001` | Optional (`null` if attached directly to the issue) |
| `uploaded_by` | External `user_id` of the uploader | `usr_01J9X7K2M4P8Q` | Required (from JWT) |
| `file_name` | Original file name | `error-screenshot.png` | Required |
| `content_type` | MIME type (`image/png`, `application/pdf`, etc.) | `image/png` | Required |
| `size_bytes` | File size in bytes (max 10 MB) | `245120` | Required |
| `storage_key` | Object key inside `Object Storage` | `issues/iss_01J9X9M112/att_01J9XC001.png` | Required |
| `status` | Upload lifecycle (`pending`, `uploaded`) | `uploaded` | Required (default `pending`) |
| `created_at` | Metadata creation timestamp (UTC) | `2026-12-10T10:20:00Z` | Required |

#### `PendingEvent` & `ProcessedEvent` *(internal sync records)*
* **`PendingEvent`:** `event_id` (PK), `event_type` (`TaskUpdated`), `payload_json`, `created_at`, `published_at` (`null` until published to `Kafka`).
* **`ProcessedEvent`:** `event_id` (PK), `processed_at` (used by `Notification Worker` to deduplicate retries).

### 8.3. Stored Facts vs. Derived Values

| Value | Kind | How it is computed |
| :--- | :--- | :--- |
| `status`, `version`, `sprint_id`, `assignee_id` | **Stored** | Persisted on `Issue` inside `Write Leader`. |
| `issueCount` | **Derived** | Total number of `Issue` rows in the active sprint or matching a query. |
| `completedIssueCount` | **Derived** | Count of `Issue` rows in the sprint with `status = 'DONE'`. |
| `daysRemaining` | **Derived** | `max(0, end_date - today)` for an `active` sprint (`null` if `end_date` is not set). |

### 8.4. Mermaid ER Diagram

```mermaid
erDiagram
    EXTERNAL_USER {
        string user_id PK "External identity (JWT sub)"
    }
    PROJECT {
        string project_id PK
        string project_key UK
        string name
        integer next_issue_number
        boolean active
        datetime created_at
    }
    PROJECT_MEMBER {
        string project_id PK,FK
        string user_id PK,FK
        string role
        datetime joined_at
    }
    SPRINT {
        string sprint_id PK
        string project_id FK
        string name
        string status
        date start_date
        date end_date
    }
    ISSUE {
        string issue_id PK
        string project_id FK
        string issue_key UK
        string sprint_id FK
        string issue_type
        string title
        string description
        string status
        string priority
        string assignee_id FK
        string reporter_id FK
        integer version
        datetime updated_at
    }
    TASK_HISTORY {
        string history_id PK
        string issue_id FK
        string changed_by FK
        string field_name
        string old_value
        string new_value
        datetime changed_at
    }
    COMMENT {
        string comment_id PK
        string issue_id FK
        string author_id FK
        string body
        datetime created_at
        datetime updated_at
    }
    ATTACHMENT {
        string attachment_id PK
        string issue_id FK
        string comment_id FK "Nullable (if attached to issue)"
        string uploaded_by FK
        string file_name
        string content_type
        integer size_bytes
        string storage_key
        string status
        datetime created_at
    }
    PENDING_EVENT {
        string event_id PK
        string event_type
        string payload_json
        datetime created_at
        datetime published_at
    }
    PROCESSED_EVENT {
        string event_id PK
        datetime processed_at
    }

    EXTERNAL_USER ||--o{ PROJECT_MEMBER : "belongs to (1:N)"
    PROJECT ||--o{ PROJECT_MEMBER : "has members (1:N)"
    PROJECT ||--o{ SPRINT : "contains (1:N)"
    PROJECT ||--o{ ISSUE : "owns (1:N)"
    SPRINT ||--o{ ISSUE : "groups (0..1:N)"
    ISSUE ||--o{ TASK_HISTORY : "logs changes (1:N)"
    ISSUE ||--o{ COMMENT : "has comments (1:N)"
    ISSUE ||--o{ ATTACHMENT : "has attachments (1:N)"
    COMMENT ||--o{ ATTACHMENT : "may include (0..1:N)"
```

---

## 9. Client Endpoints and API Policies

*(Convention: **camelCase** for all JSON API fields.)*

### 9.1. Endpoint Inventory

| Product action | Method and versioned path | Parameters or body | Success | Access rule |
| :--- | :--- | :--- | :--- | :--- |
| View active sprint board | `GET /v1/projects/{projectKey}/board` | Path: `projectKey`; Query: `status`, `assigneeId`, `q` | `200 OK` | Authenticated `ProjectMember` |
| Search & list backlog/project issues | `GET /v1/projects/{projectKey}/issues` | Path: `projectKey`; Query: `sprintId`, `issueType`, `status`, `q`, `limit`, `cursor` | `200 OK` | Authenticated `ProjectMember` |
| View issue detail | `GET /v1/issues/{issueKey}` | Path: `issueKey` | `200 OK` | Authenticated `ProjectMember` of issue's project |
| Create a new issue | `POST /v1/projects/{projectKey}/issues` | Path: `projectKey`; Body: `issueType`, `title`, `description`, `priority`, `sprintId`, `assigneeId` | `201 Created` | Authenticated `ProjectMember` (`reporterId` from JWT) |
| Move or update an issue | `PATCH /v1/issues/{issueKey}` | Path: `issueKey`; Body: `status`, `assigneeId`, `sprintId`, `version` (required) | `200 OK` | Authenticated `ProjectMember` |
| List comments on an issue | `GET /v1/issues/{issueKey}/comments` | Path: `issueKey`; Query: `limit`, `cursor` | `200 OK` | Authenticated `ProjectMember` |
| Add a comment to an issue | `POST /v1/issues/{issueKey}/comments` | Path: `issueKey`; Body: `body` | `201 Created` | Authenticated `ProjectMember` (`authorId` from JWT) |
| Request upload URL for attachment | `POST /v1/issues/{issueKey}/attachments` | Path: `issueKey`; Body: `fileName`, `contentType`, `sizeBytes` | `201 Created` | Authenticated `ProjectMember` (`uploadedBy` from JWT) |
| List attachments with download URLs | `GET /v1/issues/{issueKey}/attachments` | Path: `issueKey` | `200 OK` | Authenticated `ProjectMember` |
| Complete active sprint | `POST /v1/sprints/{sprintId}/complete` | Path: `sprintId`; Body: `moveUnfinishedTo` (`backlog` \| `nextSprintId`) | `200 OK` | Authenticated `ProjectMember` with `admin` role |

### 9.2. Single JSON Error Shape

All errors (`400`, `401`, `403`, `404`, `409`, `429`, `500`) use the same JSON structure:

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

### 9.3. Detailed Operation Examples

#### 1) `GET /v1/projects/{projectKey}/issues` (Filtered Page & Empty Result)
* **Query parameters:** `sprintId` (optional, or `backlog`), `status` (`TO_DO` | `IN_PROGRESS` | `IN_REVIEW` | `DONE`), `q` (1–64 chars search on `issueKey` or `title`), `limit` (1–100, default `20`), `cursor` (optional opaque token).
* **Statuses:** `200 OK`, `400 Bad Request`, `401 Unauthorized`, `404 Not Found` (if project does not exist or user is not a member), `429 Too Many Requests`.

**Example 1 — Filtered page (`GET /v1/projects/CORE/issues?status=IN_PROGRESS&limit=1`):**
```json
{
  "items": [
    {
      "issueKey": "CORE-42",
      "issueType": "TASK",
      "title": "Add Redis cache for board",
      "status": "IN_PROGRESS",
      "priority": "HIGH",
      "sprintId": "spr_01J9X8Z001",
      "assigneeId": "usr_01J9X7K2M4P8Q",
      "version": 4,
      "updatedAt": "2026-12-10T09:15:00Z"
    }
  ],
  "nextCursor": "eyJpc3N1ZUtleSI6IkNPUkUtNDIifQ==",
  "totalMatched": 7
}
```

**Example 2 — Empty result (`GET /v1/projects/CORE/issues?q=nonexistent`):**
```json
{
  "items": [],
  "nextCursor": null,
  "totalMatched": 0
}
```

#### 2) `POST /v1/projects/{projectKey}/issues`
* **Input model:** excludes server-controlled fields (`issueId`, `issueKey`, `reporterId`, `version`, `updatedAt`).
```json
{
  "issueType": "BUG",
  "title": "Handle 409 conflict dialog",
  "description": "Refresh card when version mismatches",
  "priority": "MEDIUM",
  "sprintId": "spr_01J9X8Z001",
  "assigneeId": "usr_01J9X7K2M4P8Q"
}
```
* **Response (`201 Created`):**
```json
{
  "issueKey": "CORE-43",
  "issueType": "BUG",
  "title": "Handle 409 conflict dialog",
  "status": "TO_DO",
  "priority": "MEDIUM",
  "sprintId": "spr_01J9X8Z001",
  "assigneeId": "usr_01J9X7K2M4P8Q",
  "reporterId": "usr_01J9X7K2M4P8Q",
  "version": 1,
  "updatedAt": "2026-12-10T10:00:00Z"
}
```

#### 3) `PATCH /v1/issues/{issueKey}`
* **Input model:** `version` is **required**; optional fields: `status`, `assigneeId`, `sprintId`, `title`.
```json
{
  "status": "IN_REVIEW",
  "version": 4
}
```
* **Success (`200 OK`):** returns updated issue with `"version": 5`.
* **Conflict (`409 Conflict` when `version` != 4):**
```json
{
  "error": {
    "code": "VERSION_CONFLICT",
    "message": "Issue CORE-42 was modified by another user. Refresh and retry.",
    "details": [
      {
        "field": "version",
        "issue": "Expected version 5, got 4"
      }
    ]
  }
}
```

#### 4) `POST /v1/issues/{issueKey}/comments`
* **Input model:** `{ "body": "Tested on staging, looks good." }` (`authorId` comes from JWT, never from body).
* **Response (`201 Created`):**
```json
{
  "commentId": "cmt_01J9XB001",
  "issueKey": "CORE-42",
  "authorId": "usr_01J9X7K2M4P8Q",
  "body": "Tested on staging, looks good.",
  "createdAt": "2026-12-10T10:15:00Z"
}
```

#### 5) `POST /v1/issues/{issueKey}/attachments`
* **Input model:** `{ "fileName": "error-screenshot.png", "contentType": "image/png", "sizeBytes": 245120, "commentId": "cmt_01J9XB001" }` (`commentId` is optional, `null` if attached directly to the issue; max `10485760` bytes / 10 MB).
* **Response (`201 Created`):** returns `attachmentId` and a short-lived presigned `uploadUrl` so the client uploads the binary directly to `Object Storage`.
```json
{
  "attachmentId": "att_01J9XC001",
  "commentId": "cmt_01J9XB001",
  "status": "pending",
  "uploadUrl": "https://storage.sprintboard.example.com/issues/iss_01J9X9M112/att_01J9XC001.png?X-Amz-Expires=300&..."
}
```

### 9.4. Shared API Policies

1. **API Versioning:**
   * Major version is in the URL path: `/v1/...`.
   * *Compatible change (stays in `/v1`):* adding an optional response field (e.g., `labels` on `Issue`) or an optional query filter with the existing default.
   * *Breaking change (requires `/v2`):* renaming a public field (e.g., `issueKey` → `key`) or making an optional request field required.
2. **Authentication and Access:**
   * `Authorization: Bearer <JWT>` on every request (`401 Unauthorized` if missing/invalid).
   * Server extracts `user_id` from JWT `sub` and checks `ProjectMember` on every read and write. Non-members receive `404 Not Found` so private project existence is not leaked.
3. **Pagination and Rate Limits (`429`):**
   * Opaque `cursor` + `limit` (default `20`, max `100`), ordered deterministically by `issueKey`; `nextCursor: null` indicates the last page. Clients must keep the same filters when following `nextCursor`.
   * On `429 Too Many Requests`, the server returns `ErrorResponse` (`RATE_LIMIT_EXCEEDED`) and a `Retry-After` header (seconds); clients wait at least `Retry-After` and apply exponential backoff.

### 9.5. Internal Server Integrations
* `Notification Worker` consumes `TaskUpdated` events from `Kafka` and calls the external Email/Slack provider (server-to-server, no client endpoints).
* `Redis L2` cache copies (`board:{boardId}:active`) are internal performance details and have no client endpoints.

---

## 10. Client Flow Walkthrough

**Flow:** `Open active sprint board → open one Issue → move it to In Review`  
**Base URL:** `https://api.sprintboard.example.com`  
**Auth header on all calls:** `Authorization: Bearer <JWT>`

1. **Load active board:** `GET /v1/projects/CORE/board` → `200 OK` with active `sprint` (`Sprint 14`, `daysRemaining: 4`, `issueCount: 12`, `completedIssueCount: 5`) and list of issues.
2. **Open issue detail:** `GET /v1/issues/CORE-42` → `200 OK` with full description, `status: "IN_PROGRESS"`, `version: 4`.
3. **Move issue to In Review:** `PATCH /v1/issues/CORE-42` with `{"status": "IN_REVIEW", "version": 4}` → `200 OK` with `status: "IN_REVIEW"`, `version: 5`.

| UI State | Behavior shown to the user |
| :--- | :--- |
| **Loading** | Skeleton cards on the board columns; disabled Save/Move button while `PATCH` is in flight. |
| **Success** | Moves `CORE-42` into `In Review` and updates local `version` to `5`. |
| **Empty** | If `items: []` on the board or search, shows `"No issues match your filters"` with a `"Clear filters"` button. |
| **Error** | `401`: redirect to login. `409`: show `"Updated by someone else"`, refresh `CORE-42` to latest version. `429`: show `"Too many requests, retrying in Xs"` using `Retry-After`. `503`: show `"Temporary error, retry"`. |
