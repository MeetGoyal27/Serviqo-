# Architecture

Answer each of these, in your own words, once the system has taken real shape.

- **What are the moving pieces, and how do they talk to each other?**

  Serviqo is a single Django web application (`config/` for project configuration and `tickets/` for domain models, business rules, views, and templates) backed by a relational database (SQLite during local development, PostgreSQL in production via `dj-database-url`). Static assets are served by WhiteNoise in production without a separate CDN or asset server.

- **Where does each piece run?**

  - Locally: Django's development server runs inside a Python virtual environment (`.venv/`), talking to `db.sqlite3` on disk.
  - Production: Deployed via `render.yaml` (Render Blueprint) as a free-tier Python web service (`serviqo`) running Gunicorn behind Render's TLS proxy, connected to a managed PostgreSQL instance (`serviqo-db`) via `DATABASE_URL`. During deploys, `build.sh` installs dependencies, runs `collectstatic`, applies migrations, and runs the idempotent `seed_demo` command, while `RENDER_EXTERNAL_HOSTNAME` automatically configures `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`.

- **What is the request path for one representative user action, end to end?**

  When an agent logs a customer reply on a `Pending` ticket, the browser sends a CSRF-protected `POST` request to the Django view, which checks `@login_required` and delegates to `tickets.services.add_reply()`. Inside `@transaction.atomic`, `add_reply()` verifies ticket visibility, saves the `Reply` row, appends a `REPLY_ADDED` entry to `TicketHistory`, and then calls `change_ticket_status()` to move the ticket from `Pending` to `Open`, add the elapsed pause duration to `total_pending_seconds`, clear `pending_started_at`, and append a `STATUS_CHANGED` entry to `TicketHistory`. Everything commits together or rolls back on error, then the view redirects back to the ticket page.

- **What did you decide *not* to build, and why?**

  - No separate SPA frontend (React/Vue) or REST API layer, to keep the 12-hour scope focused on business rules, security, and tests.
  - No customer-facing login portal: customers email the support address and staff log customer replies explicitly on the ticket, matching the two-role brief (`Supervisor` and `Agent`).
  - No optional stretch features (canned responses, knowledge base, auto-routing, ticket merging) until all 10 required goals are complete and tested.
