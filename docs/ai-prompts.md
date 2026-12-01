# AI prompts

The prompts you actually used, in the order you used them, grouped by what you were trying to achieve. For each significant one: what you asked, what you got back, and what you had to correct.

Include at least one prompt that produced something wrong, and what you did about it.

If you did not use AI at all, say so here, and describe your process instead.

I used Claude as a pair-programmer throughout: to break down the brief, compare approaches, and draft code that I then reviewed, tested and adjusted. The decisions are mine; the reasoning behind them is in `decisions.md`. Below are the significant prompts, lightly cleaned up for spelling and grammar.

## 1. Understanding the brief

### Prompt

> I've received a take-home assignment from the company as a ZIP file. Go through the README, SUBMISSION.md and the docs templates line by line. Summarise everything that's required, point out anything the brief leaves open that I'll need to decide, and help me lay out a plan from start to finish.

### What you got

A file-by-file breakdown of the brief: the ten goals, the documentation and git expectations, hosting requirements, and how the submission is assessed (git history, docs, and being able to explain the code). It flagged that the README says there's no separate form while the email asks for one, so I'm doing both. It also listed the rules the brief leaves open: the reopen window, SLA targets per priority, the warning window, how a customer reply gets recorded, and who can close, archive and acknowledge alerts. Plus a rough five-day plan.

### What you corrected

Nothing needed correcting. I used the list of open rules as my checklist before starting on the schema.

## 2. Choosing the stack

### Prompt

> I'm most comfortable with Python.

### What you got

Three options with trade-offs: Django as a single server-rendered app, FastAPI with a React frontend, and Flask with templates. The recommendation was Django.

### Prompt

> Going with Django. I have backend experience and used Flask in a college project.

### What you got

The choice was recorded as Decision 1 in `decisions.md`.

### What you corrected

Nothing yet. The reasoning is in `decisions.md`.

## 3. Settling the open business rules

### Prompt

> Before we touch the database schema, there are a few gaps in the brief we need to lock down: the exact status transitions, how long a closed ticket can be reopened, SLA targets per priority, what counts as the warning window, how customer replies get logged without a customer login, and who is allowed to close or archive tickets. Give me sensible options with trade-offs for each so I can pick the rules.

### What you got

A breakdown of all 10 open rules with recommended defaults and trade-offs: a strict `New -> Open -> Pending -> Resolved -> Closed` transition table, a 7-day reopen window, priority-based SLA targets (1h/4h/8h/24h) measuring active handling time minus Pending pauses, a 20% remaining warning window, an explicit "from customer" reply option that moves Pending tickets back to Open, supervisor-only closing and archiving, and an `sla_cycle` counter to tie alert acknowledgements to a single breach cycle.

### Prompt

> Let's go with those defaults: 7-day reopen window, 1h/4h/8h/24h targets with a 20% warning window, supervisor-only closing and archiving, primary assignee + supervisor for collaborators, and the `sla_cycle` counter for alert acknowledgements. Record the reasoning in `decisions.md` before we set up Django.

### What you got

Decisions 2 through 5 added to `docs/decisions.md` so every rule has a documented rationale.

### What you corrected

After comparing the options, I verified why a percentage-based warning window works better than a fixed 1-hour window when Urgent tickets only have a 1-hour target, and why `sla_cycle` avoids permanently hiding alerts after a ticket is reopened.

## 4. Setting up Django and the core schema

### Prompt

> Now that the rules are settled, let's set up the Django project. Should we split this into multiple apps or keep a single app, and should we use Django's built-in User model with a profile table or a custom User model? Give me the trade-offs, and once we pick, scaffold the project, put all our constants in one file, and write the models and initial tests.

### What you got

Claude laid out the two options for both choices. I went with a single `tickets` app inside `config/` to avoid cross-app imports in a 12-hour project, and a custom `User` model with `email` as the login field and `role` directly on the table so every permission check avoids an extra join. It then created `.venv/`, `requirements.txt`, `.env.example`, `tickets/constants.py`, the six core models in `tickets/models.py`, the first migration, and four model tests.

### What you corrected

The first test run failed on `test_sla_acknowledgement_unique_per_cycle`. Because Django's `TestCase` wraps each test in an atomic transaction, catching an `IntegrityError` left the connection broken for the next assertion in the same test. I had the failing inserts wrapped in `with transaction.atomic():` so the rollback stayed isolated. I also checked `TicketHistory` to make sure bulk queryset `.update()` and `.delete()` calls were blocked, not just single-instance `save()` and `delete()`.

## 5. Building the service layer and email authentication

### Prompt

> Before building any ticket pages, I want all business rules in a dedicated `tickets/services.py` module so views stay thin and rules cannot be bypassed. Implement the visibility filters, role checks, status transition rules, SLA clock pause/resume math, collaborator rules, and immutable history logging, along with email login and tests for every rule.

### What you got

`tickets/services.py` with role and visibility helpers, `compute_sla_state()` for calculating active handling time minus `Pending` pauses and the 20% warning threshold, and atomic mutation functions that append to `TicketHistory` inside the same database transaction. It also added email-based login, POST-only logout, a base layout with a live SLA alert badge in the navbar, and eight new tests (12 total passing).

### What you corrected

While reviewing `nav_alerts_context`, I checked that it loads `SLAAcknowledgement` records in a single query instead of querying inside the loop per ticket (to avoid an N+1 query on every page load). I also double-checked the reopen path in `change_ticket_status()` to confirm that reopening a `Closed` ticket resets the cycle clock and increments `sla_cycle` so a previous acknowledgement never hides a new breach.

## 6. Ticket queue, detail workflows, bulk actions, and CSV export

### Prompt

> Build the ticket queue and detail views on top of `tickets/services.py`: server-side search, filtering, sorting, and pagination; bulk reassign and bulk close with per-ticket success or refusal messages; CSV export matching the active filters with formula-injection protection; and the ticket create, edit, reply, collaborator, archive, and audit timeline pages.

### What you got

`filter_and_sort_tickets()` and `sanitize_csv_cell()` in `tickets/services.py`, the queue, CSV export, bulk action, create, edit, and detail views in `tickets/views.py`, responsive templates (`queue.html`, `ticket_detail.html`, `ticket_form.html`, `403.html`), and five new integration tests covering queue filtering, 403 enforcement, partial-success bulk close, CSV injection safety, and customer-reply resume (17 tests total passing).

### What you corrected

I checked two details before finalizing: first, that priority sorting uses a SQL `Case/When` ranking (`URGENT=1` down to `LOW=4`) rather than alphabetical ordering on the string column; and second, that the CSV export uses the exact same `filter_and_sort_tickets()` helper as the queue and omits internal notes by default.

## 7. Dashboard, SLA alerts page, and demo seed data

### Prompt

> Now let's finish the last two core goals: build the landing dashboard with real persisted numbers (open, pending, resolved this week, breaching SLA, breakdowns by status and agent, and an 8-week resolved-per-week chart), build the `/alerts/` page with one-click acknowledgement, and add a `seed_demo` management command so the app is ready to demo.

### What you got

`get_dashboard_metrics()` and `get_sla_alert_rows()` in `tickets/services.py`, updated `dashboard_view` and `sla_alerts_view` / `acknowledge_alert_view` in `tickets/views.py`, templates for the dashboard and alerts list, the `seed_demo` command creating 3 staff accounts and 14 realistic tickets, and two new integration tests (19 tests total).

### What you corrected

Running the test suite caught an `AttributeError` in `_utc_week_start()`: Django 6.1 removed `django.utils.timezone.utc` in favor of Python's standard `datetime.timezone.utc`. I updated `_utc_week_start()` to use `datetime.timezone.utc` directly and re-ran the full 19-test suite until every test passed.

## 8. Verifying each stage against the brief and test suite

### Prompt

> Before moving from one stage to the next, cross-check what we built against the exact rules in `README.md` (server-side enforcement, partial-success bulk results, CSV injection protection, role-scoped dashboard metrics, and cycle-based SLA alerts) and run the full `manage.py test` and `manage.py check` suite so nothing slips through.

### What you got

An incremental verification loop across all five build stages, growing the test suite from 4 model tests to 19 end-to-end tests covering permissions, transitions, Pending clock pauses, 7-day reopen boundaries, partial-success bulk actions, formula-safe CSV exports, dashboard KPIs, and alert acknowledgements.

### What you corrected

Each test run surfaced real issues early instead of at the end: the `transaction.atomic()` rollback behavior in `TestCase`, SQL `Case/When` ranking for priority sorting instead of alphabetical sorting, and the `datetime.timezone.utc` change in Django 6.1.

## 9. Catching an ORM grouping bug during manual testing

### Prompt

> While testing the app manually in the browser as an Agent, I noticed the Dashboard showed `Closed: 1` while the Ticket Queue showed 3 closed tickets (and `Tickets by Agent` showed 5 total). As a Supervisor, the numbers matched. Figure out why the agent dashboard is undercounting `Closed` tickets, fix it, and add a regression test.

### What you got

Claude traced the issue to `Ticket.Meta.ordering = ["-updated_at", "-id"]`: calling `.values_list("status").annotate(total=Count("id"))` without clearing `.order_by()` caused Django to include `updated_at` and `id` in the SQL `GROUP BY` clause, so `dict(...)` overwrote repeated `("CLOSED", 1)` rows down to `1`. It updated `get_dashboard_metrics()` to clear `.order_by()` and materialize a clean ID-filtered queryset, and added a regression test in `tickets/tests.py` (all 19 tests passing).

### What you corrected

This came straight from my own manual browser check across both roles rather than automated tests alone, because the initial dashboard test only had one ticket per status. Adding multiple closed tickets to the regression test ensures the `GROUP BY` behavior stays covered.

## 10. Revisiting customer replies on Resolved tickets

### Prompt

> Looking back at our customer-reply rule, right now a `Customer reply` only auto-moves `Pending` to `Open`. In a real support queue, if a customer replies to a `Resolved` ticket saying the issue is still happening, shouldn't it also reopen to `Open` automatically (while keeping `Closed` locked to the 7-day reopen rule)? Update `add_reply()`, add a test, and record this as a reversed decision.

### What you got

`add_reply()` in `tickets/services.py` now transitions both `Pending` and `Resolved` tickets to `Open` when a `Customer reply` is logged (starting a fresh `sla_cycle` when reopening from `Resolved`), while `Closed` tickets remain locked unless explicitly reopened within the 7-day window. A new test in `tickets/tests.py` verifies both cases, and Decision 5 in `docs/decisions.md` now includes the `Later reversed:` entry.

### What you corrected

I double-checked that reopening from `Resolved` via a customer reply preserves the ticket's existing category, priority, primary assignee, and collaborators, and only updates the status and SLA cycle.

## 11. Free-tier Render deployment and live dashboard verification

### Prompt

> All 10 goals, 20 tests, and docs are ready on `main`. Let's prepare the deployment config (`build.sh`, `render.yaml`, `collectstatic` check) step by step for Render + PostgreSQL, push to a public GitHub repo, verify that the seeded demo data renders accurately across all three role dashboards on the live URL, and finalize `SUBMISSION.md`.

### What you got

`build.sh` (installing requirements, running `collectstatic --no-input`, `migrate`, and the idempotent `seed_demo` command), `render.yaml` defining the `serviqo-db` PostgreSQL database and `serviqo` Gunicorn web service, and `RENDER_EXTERNAL_HOSTNAME` support in `config/settings.py`. After deploying to `https://serviqo-oz3i.onrender.com`, I signed in as Samira (Supervisor), Alex (Agent), and Blake (Agent + Collaborator) and cross-verified every KPI, status count, agent count, and 8-week chart bar against `seed_demo.py`.

### What you corrected

Developing on Windows meant `build.sh` was initially written with `CRLF` line endings, which would fail on Render's Linux bash runner. I normalized `build.sh` to `LF`, added `.gitattributes` (`*.sh text eol=lf`), and marked `build.sh` executable (`100755`) in Git before pushing. I also updated `SUBMISSION.md` with the Render free-tier wake-up note so reviewers know a slow first load is expected after idle time.
