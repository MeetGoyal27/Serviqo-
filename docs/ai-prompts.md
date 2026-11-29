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

> Let's scaffold the Django project using a single `config/` folder and one `tickets/` app, with a custom `User` model that logs in by email and stores the role directly on the user table. Set up `tickets/constants.py` with the rules we agreed on, create the core models (`User`, `Ticket`, `TicketCollaborator`, `Reply`, `TicketHistory`, `SLAAcknowledgement`), and add model tests to verify the constraints.

### What you got

A working Django 6.1 project in `.venv/` with `requirements.txt` and `.env.example`, `config/settings.py` configured for `dj-database-url` and WhiteNoise, centralized constants in `tickets/constants.py`, the six core models in `tickets/models.py`, initial migrations applied cleanly, and four model tests in `tickets/tests.py`.

### What you corrected

When running the initial test suite, the duplicate-record `IntegrityError` test failed on the following query because Django's `TestCase` wraps each test in an atomic block, and a caught `IntegrityError` leaves that block broken. I had the test updated to wrap the expected-failure inserts in `with transaction.atomic():` so the rollback stays isolated and the rest of the test can verify that a new `sla_cycle` still works. I also reviewed `TicketHistory` to make sure bulk `.update()` and `.delete()` calls on the queryset are blocked alongside single-row `save()` and `delete()`.
