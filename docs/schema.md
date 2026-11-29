# Schema

Answer each of these, in your own words.

- **Table by table: what columns and types does each one have?**

  1. **`tickets_user` (`User`):** `id` (bigint PK), `password` (varchar 128), `last_login` (timestamptz, nullable), `is_superuser` (bool), `email` (varchar 254, unique), `full_name` (varchar 150), `role` (varchar 20, `SUPERVISOR` or `AGENT`, indexed), `is_active` (bool), `is_staff` (bool), `date_joined` (timestamptz).
  2. **`tickets_ticket` (`Ticket`):** `id` (bigint PK), `subject` (varchar 255), `description` (text), `requester_name` (varchar 150), `requester_email` (varchar 254), `priority` (varchar 20, indexed), `category` (varchar 20, indexed), `status` (varchar 20, indexed), `primary_assignee_id` (FK to `User`, `PROTECT`), `created_by_id` (FK to `User`, `PROTECT`), `is_archived` (bool, indexed), `archived_at` (timestamptz, nullable), `archived_by_id` (FK to `User`, `SET_NULL`, nullable), `sla_cycle` (positive int, default 1), `sla_started_at` (timestamptz), `pending_started_at` (timestamptz, nullable), `total_pending_seconds` (positive int, default 0), `resolved_at` (timestamptz, nullable), `closed_at` (timestamptz, nullable), `created_at` (timestamptz, indexed), `updated_at` (timestamptz, indexed). Composite indexes on `(is_archived, status)`, `(is_archived, primary_assignee_id)`, and `(status, priority)`.
  3. **`tickets_ticketcollaborator` (`TicketCollaborator`):** `id` (bigint PK), `ticket_id` (FK to `Ticket`, `CASCADE`), `user_id` (FK to `User`, `CASCADE`), `added_by_id` (FK to `User`, `SET_NULL`, nullable), `added_at` (timestamptz).
  4. **`tickets_reply` (`Reply`):** `id` (bigint PK), `ticket_id` (FK to `Ticket`, `CASCADE`), `author_id` (FK to `User`, `PROTECT`), `kind` (varchar 20: `AGENT_PUBLIC`, `AGENT_INTERNAL`, or `CUSTOMER`, indexed), `body` (text), `created_at` (timestamptz, indexed).
  5. **`tickets_tickethistory` (`TicketHistory`):** `id` (bigint PK), `ticket_id` (FK to `Ticket`, `CASCADE`), `actor_id` (FK to `User`, `PROTECT`), `event_type` (varchar 30, indexed), `old_value` (varchar 255), `new_value` (varchar 255), `note` (text), `created_at` (timestamptz, indexed).
  6. **`tickets_slaacknowledgement` (`SLAAcknowledgement`):** `id` (bigint PK), `ticket_id` (FK to `Ticket`, `CASCADE`), `sla_cycle` (positive int), `acknowledged_by_id` (FK to `User`, `PROTECT`), `acknowledged_at` (timestamptz).

- **Which relationships are one-to-many, and which are many-to-many?**

  - **One-to-many:** `User` to `Ticket` (both as `primary_assignee` and `created_by`), `Ticket` to `Reply`, `User` to `Reply` (author), `Ticket` to `TicketHistory`, `User` to `TicketHistory` (actor), `Ticket` to `SLAAcknowledgement`, and `User` to `SLAAcknowledgement`.
  - **Many-to-many:** `Ticket` to `User` for collaborators, implemented through the explicit join table `TicketCollaborator` so we can enforce uniqueness and record who added each collaborator and when.

- **Which constraints are enforced by the database, and which by application code, and why did you draw the line there?**

  - **Database-enforced:** Unique email on `User`, unique `(ticket, user)` on `TicketCollaborator` (`uniq_ticket_collaborator`), unique `(ticket, sla_cycle)` on `SLAAcknowledgement` (`uniq_sla_ack_per_cycle`), foreign-key `PROTECT` rules so users with tickets or audit records cannot be deleted, and `NOT NULL` / column length constraints.
  - **Application-enforced:** Status transition graph (`ALLOWED_STATUS_TRANSITIONS`), role checks (supervisor-only closing, archiving, and reassignment), preventing the primary assignee from being added as a collaborator, the 7-day reopen window, and append-only immutability on `TicketHistory` (blocking `save()` on existing rows, `delete()`, and queryset `.update()` / `.delete()`). Keeping multi-step rules and role checks in a Django service layer keeps them readable, testable, and consistent across both SQLite locally and PostgreSQL in production.

- **What did you deliberately denormalise?**

  - `total_pending_seconds` and `sla_cycle` live directly on `Ticket` instead of being recomputed from `TicketHistory` on every queue or alert check. That lets queue pages, dashboard metrics, and SLA alert calculations read active handling time directly from the ticket row without scanning every historical status transition.

- **What would break first if this had 100x the data?**

  - Computing live SLA status (warning vs breached) in Python across all active tickets would slow down as active ticket counts grow, because the SLA deadline depends on `sla_started_at + target + total_pending_seconds`. At 100x scale, storing a precomputed `sla_due_at` timestamp (recomputed on status/priority changes and Pending resume) would let PostgreSQL index and filter breached or at-risk tickets directly in SQL.
