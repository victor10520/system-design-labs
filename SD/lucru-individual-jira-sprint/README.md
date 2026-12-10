# Individual Project: Jira Clone — Sprint Management System

---

## Documents

1. **[`SYSTEM-DESIGN.md`](./SYSTEM-DESIGN.md)** — **Whole-system design document** (*High-Level Design*):
   * Problem, actors, goals, non-goals, and constraints;
   * Functional requirements (`MUST`, `SHOULD`, `MUST NOT`);
   * Quality targets and workload estimates (`QR-1`..`QR-5`, N−1 redundancy);
   * Architecture (C4 System View & Container View: `Web App`, `Load Balancer (L7)`, stateless `API Service`, `Redis L2`, `PostgreSQL Write Leader + Read Replicas`, `Kafka`, `Notification Worker`);
   * Main user flow, success point, and dependency failure behavior;
   * Whole-system flow, dependency failures, comparison of two options, and risks/open questions;
   * **Data model & ER diagram** (`Project`, `ProjectMember`, `Sprint`, `Issue`, `TaskHistory`, `PendingEvent`, `ProcessedEvent`, external `User`);
   * **REST API contract & policies** (`/v1` endpoints, single JSON error shape, `409` conflict, pagination, `429` handling) and client flow walkthrough.

2. **[`FEATURE-DESIGN-1.md`](./FEATURE-DESIGN-1.md)** — **Feature design document 1** (*Medium-Level Design*):
   * **Selected feature:** *Updating a Task on the Active Sprint Board with Concurrency Checks (`version`), Board Cache Invalidation, and Reliable Notifications via Kafka*;
   * Important stored records and correctness rules (`Issue`, `Sprint`, `PendingEvent`, `ProcessedEvent`);
   * Normal path, concurrent edit conflict (`409 Conflict`), and crash/Kafka recovery path;
   * Comparison of two viable options and ADR;
   * Risks and open questions.

3. **[`FEATURE-DESIGN-2.md`](./FEATURE-DESIGN-2.md)** — **Feature design document 2** (*Medium-Level Design*):
   * **Selected feature:** *Uploading and Downloading Issue & Comment Attachments via Object Storage (`Presigned URLs`)*;
   * Two-phase visibility (`pending` → `uploaded`), `ProjectMember` access checks, and `Attachment Cleanup Worker`;
   * Normal upload/confirm path, abandoned upload cleanup, and `Object Storage` outage handling;
   * Comparison of two viable options (API/DB proxy vs. Presigned URLs + Object Storage) and ADR;
   * Risks and open questions.
