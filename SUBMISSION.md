# Submission

Fill this in and commit it. This is the first file we open.

## Links

- **GitHub repository:** https://github.com/MeetGoyal27/Serviqo-
- **Live application:** https://serviqo-oz3i.onrender.com

## Notes for the reviewer

Seeded with `python manage.py seed_demo` (3 staff accounts and 14 tickets across all statuses, priorities, collaborators, internal/customer replies, SLA warning/breach states, and 8 weeks of resolution history).

Hosted on Render's free tier (Web Service + PostgreSQL). If the service has been idle, the first request may take 30 to 60 seconds to wake up before responding normally.

## Demo credentials

| Role | Email | Password |
|------|-------|----------|
| Supervisor | `supervisor@serviqo.local` | `ServiqoSup123!` |
| Agent (Primary) | `alex@serviqo.local` | `ServiqoAgent123!` |
| Agent (Collaborator) | `blake@serviqo.local` | `ServiqoAgent123!` |

## Stack

| Layer | What you used | Why |
|-------|---------------|-----|
| Frontend | Django server-rendered HTML/CSS templates | Keeps the 12-hour scope focused on business rules and server-side security without SPA/CORS overhead. |
| Backend | Python 3.13 + Django 6.1 (`config/` + `tickets/`) | Built-in auth, ORM migrations, CSRF protection, and test runner out of the box. |
| Database | SQLite (local) / PostgreSQL (production) | Zero-setup local development with `dj-database-url` switching cleanly to PostgreSQL in production. |
| Hosting | Free-tier PaaS (Gunicorn + WhiteNoise) | Single-service deployment serving both views and static files. |

## Goal checklist

Mark each honestly. Partial is fine; say what is partial.

| # | Goal | Status | Notes |
|---|------|--------|-------|
| 1 | Accounts, auth, and roles | Done | Email/password login, Supervisor and Agent roles, server-side enforcement on all views and actions. |
| 2 | Ticket creation, editing, archive/restore | Done | Create/edit forms, Supervisor-only archive/restore, archived tickets excluded from default views. |
| 3 | Replies and internal notes | Done | Chronological replies with distinct styling for Agent Public, Agent Internal Note, and Customer Reply. |
| 4 | Ticket lifecycle and SLA clock | Done | Strict `New -> Open -> Pending -> Resolved -> Closed`, Pending pause/resume, 7-day reopen window. |
| 5 | Primary assignees and collaborators | Done | One primary assignee, multiple unique collaborators, collaborator visibility and edit/reply rights. |
| 6 | Queue search, filtering, sorting, pagination | Done | Server-side search, filters, SQL priority ranking, pagination preserving query params, total count. |
| 7 | Bulk actions and CSV export | Done | Partial-success bulk reassign/close with per-ticket reasons; formula-safe filtered CSV export. |
| 8 | Dashboard | Done | Real persisted KPIs, status/agent breakdowns, and 8-week resolved-per-week chart scoped by role. |
| 9 | Immutable ticket history | Done | Append-only `TicketHistory` blocking `save()` updates, `delete()`, and bulk queryset `.update()`/`.delete()`. |
| 10 | SLA alerts | Done | `/alerts/` page and live navbar badge, cycle-based acknowledgement, reappears on reopen + new breach. |

## How much time did you actually spend?

Approximately 12 hours across five focused sessions (planning, core implementation, manual cross-role verification, Render deployment, and documentation).

## What would you do next, with another 12 hours?

Store a precomputed `sla_due_at` timestamp on `Ticket` so PostgreSQL can index and filter breached/warning tickets directly in SQL at 100x scale, add email notifications for SLA warnings, and add a canned-response library.

## What are you least happy with in this codebase, and why?

`compute_sla_state()` evaluates active tickets in Python rather than in SQL, which is simple and exact for a small support team's queue but would need a precomputed `sla_due_at` column if the active queue grew to tens of thousands of tickets.
