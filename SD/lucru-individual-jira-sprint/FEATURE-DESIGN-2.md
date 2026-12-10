# FEATURE-DESIGN-2: Uploading and Downloading Issue & Comment Attachments via Object Storage

**Level:** Medium-level design (*Feature Design*)  
**Main Components:** `Web App (SPA)`, `API Service`, `Write Leader (PostgreSQL)`, `Object Storage`, and `Attachment Cleanup Worker`

---

## 1. Why This Feature Needs a Medium-Level Design

Allowing users to attach screenshots, logs, and PDFs to issues and comments introduces problems that do not exist for small JSON text fields:
1. **API & database bottlenecks:** Passing 10 MB files through `API Service` and storing them inside `PostgreSQL` consumes API worker memory/connections and bloats database backups and WAL replication.
2. **Access control on files:** Attachments belong to private projects — only authenticated `ProjectMember` users may upload or download them.
3. **Partial failures (orphan records):** A user may request an upload, crash or close the browser before finishing the upload, leaving a `pending` metadata row in PostgreSQL (or an unlinked file in `Object Storage`).

---

## 2. Functional Requirements and Quality Targets

### Functional Requirements
* **`MUST`:** Binary attachment files **MUST** be stored in `Object Storage`, while PostgreSQL stores only metadata (`Attachment`: `file_name`, `content_type`, `size_bytes`, `storage_key`, `status`).
* **`MUST`:** Before issuing an upload or download URL, `API Service` **MUST** verify that the caller is an authenticated `ProjectMember` of the issue's project.
* **`MUST`:** `API Service` **MUST** validate `sizeBytes ≤ 10 MB` and an allowed `contentType` (e.g., `image/png`, `image/jpeg`, `application/pdf`, `text/plain`) before creating a `pending` attachment.
* **`MUST`:** If `commentId` is provided, `API Service` **MUST** verify that the comment belongs to the same `issue_id`.
* **`SHOULD`:** A background `Cleanup Worker` **SHOULD** periodically clean up `pending` attachments older than 1 hour so abandoned uploads do not accumulate.
* **`MUST NOT`:** The `API Service` **MUST NOT** proxy large file bytes or store binary blobs in `PostgreSQL`.

### Quality Targets
* **FR-1 (Metadata & URL latency):** `p95 ≤ 100 ms` for `POST /v1/issues/{issueKey}/attachments` (no file bytes transferred through `API Service`).
* **FR-2 (No broken attachments):** Users listing attachments on an issue (`GET /v1/issues/{issueKey}/attachments`) only see `status = 'uploaded'` files.
* **FR-3 (Isolation):** `Object Storage` slowness during file upload does not consume `API Service` threads or slow down sprint board reads/updates.

---

## 3. Architecture, Stored Records, and Correctness Rules

### 3.1. Component Interactions

```mermaid
flowchart LR
    web["Web App (SPA)"]
    api["API Service"]
    leader[("Write Leader (Attachment metadata)")]
    obj[("Object Storage")]
    cleaner["Attachment Cleanup Worker"]

    web -->|"1. POST /v1/issues/{key}/attachments"| api
    api -->|"2. INSERT Attachment (status='pending')"| leader
    api -->|"3. Return presigned uploadUrl (TTL 5m)"| web
    web -->|"4. PUT binary directly"| obj
    web -->|"5. POST /v1/attachments/{id}/confirm"| api
    api -->|"6. Verify object exists & set status='uploaded'"| obj
    api -->|"7. UPDATE Attachment (status='uploaded')"| leader
    cleaner -->|"8. Clean expired 'pending' rows"| leader
    cleaner -->|"9. Delete orphan objects"| obj
```

### 3.2. Important Stored Records and Invariants

* **`Attachment` (in `PostgreSQL`):**
  `attachment_id` (PK), `issue_id` (FK), `comment_id` (FK, nullable), `uploaded_by` (external `user_id`), `file_name`, `content_type`, `size_bytes`, `storage_key` (e.g., `issues/{issue_id}/{attachment_id}.png`), `status` (`pending` | `uploaded`), `created_at`.

**Correctness Rules:**
1. **Two-phase visibility (`pending` → `uploaded`):** New attachment rows start as `pending`. `GET /v1/issues/{issueKey}/attachments` filters `WHERE status = 'uploaded'`, so other team members never see an incomplete upload.
2. **Server-verified confirmation:** On `POST /v1/attachments/{attachmentId}/confirm`, `API Service` checks with `Object Storage` (HEAD request) that the object actually exists before marking `status = 'uploaded'`.
3. **Short-lived Presigned URLs:** Upload URLs expire after **5 minutes** and are scoped to the exact `storage_key` and `content_type`; download URLs expire after **15 minutes** and are generated only after checking `ProjectMember`.

---

## 4. Normal Path and Failure & Recovery Paths

### 4.1. Normal Path (Upload + Confirm + Download)

```mermaid
sequenceDiagram
    participant W as Web App
    participant API as API Service
    participant DB as Write Leader
    participant OS as Object Storage

    W->>API: POST /v1/issues/CORE-42/attachments {fileName, contentType, sizeBytes, commentId}
    API->>DB: Check ProjectMember & INSERT Attachment (status='pending')
    API-->>W: 201 Created {attachmentId, status: "pending", uploadUrl}
    W->>OS: PUT uploadUrl (binary file bytes)
    OS-->>W: 200 OK
    W->>API: POST /v1/attachments/{attachmentId}/confirm
    API->>OS: HEAD storage_key (verify file exists)
    OS-->>API: 200 OK
    API->>DB: UPDATE Attachment SET status='uploaded'
    API-->>W: 200 OK {attachmentId, status: "uploaded"}
```

### 4.2. Failure Path 1: User Abandons Upload or Browser Crashes Mid-Upload

* **What happens:** `Web App` receives `201 Created` (`status = 'pending'`), but the user closes the tab before finishing the `PUT` to `Object Storage` (or before calling `/confirm`).
* **Effect & Recovery:**
  * Other users do not see the broken file because list queries filter `status = 'uploaded'`.
  * Every 15 minutes, `Attachment Cleanup Worker` queries `SELECT * FROM attachments WHERE status = 'pending' AND created_at < now() - interval '1 hour'`, deletes any partially/orphan uploaded object at `storage_key` in `Object Storage`, and deletes the expired `pending` row from `PostgreSQL`.

### 4.3. Failure Path 2: `Object Storage` Is Temporarily Unavailable

* **What happens:** `Object Storage` returns errors on `PUT` or `HEAD`.
* **Effect & Recovery:**
  * `POST /v1/attachments/{id}/confirm` returns `503 Service Unavailable` with a retry message; `status` remains `pending` so the user can retry confirmation without re-uploading if the `PUT` already succeeded.
  * The rest of the Sprint Management System (viewing the board, moving tasks, adding text comments) continues working normally.

---

## 5. Comparing Two Viable Options and ADR

| Criterion | Option A: Proxy Uploads Through `API Service` & Store in `PostgreSQL` (`BYTEA`) | Option B: Direct Client ↔ `Object Storage` via Presigned URLs + Metadata in `PostgreSQL` *(Selected)* |
| :--- | :--- | :--- |
| **How it works** | Client sends `multipart/form-data` to `API Service`, which writes bytes into a `PostgreSQL` column. | `API Service` validates metadata and issues a presigned URL; `Web App` uploads/downloads directly with `Object Storage`. |
| **Meeting FR-1..FR-3** | Fails FR-1 and FR-3: large uploads tie up `API Service` workers and bloat PostgreSQL storage/backups. | Meets FR-1 (`≤ 100 ms` API calls) and FR-3 (`API Service` never handles file bytes). |
| **Benefits** | Single storage system; no `pending` state or `Cleanup Worker` needed. | Scales effortlessly for large files; keeps `PostgreSQL` small and fast for board/task queries. |
| **Costs / Risks** | Poor scalability for files; slows down DB replication and backups. | Requires a two-step flow (`pending` → `confirm`), `Object Storage` CORS setup, and a `Cleanup Worker`. |

### ADR: Use Presigned URLs with `Object Storage` for Issue and Comment Attachments

* **Context:** Issues and comments need file attachments (up to 10 MB), while `PostgreSQL` and `API Service` must remain fast for the 2,000 RPS sprint board workload.
* **Decision:** Choose **Option B** (direct upload/download with `Object Storage` via presigned URLs and `pending` → `uploaded` metadata in `PostgreSQL`).
* **Deciding reason:** Keeps binary data out of `PostgreSQL` and offloads file transfer bandwidth from `API Service` instances.
* **Negative consequence:** Upload requires two API calls (request URL + confirm) and a `Cleanup Worker` to remove abandoned `pending` records.

---

## 6. Risks and Open Questions

| Type | Description | Owner | Next Action / When Needed |
| :--- | :--- | :--- | :--- |
| **Risk** | A malicious user uploads a disguised executable or oversized file directly to `uploadUrl`. | Security / Backend Engineer | Enforce `content-length-range` and exact `Content-Type` conditions inside the presigned URL policy and verify `HEAD` size on `/confirm`. |
| **Open Question** | Should attachments be permanently deleted from `Object Storage` when an `Issue` or `Comment` is deleted, or soft-deleted for 30 days? | Product Owner + Platform | Decide retention policy **before implementing `DELETE /v1/comments/{id}`**. |
| **Open Question** | What is the maximum total attachment quota per project in v1 (e.g., 10 GB)? | Product Owner | Confirm storage quota **before production launch**. |
