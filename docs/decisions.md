# Decisions

Log the decisions that actually shaped this codebase, the ones where a real alternative existed and
you picked one. At least five entries. For each: what you chose, what you rejected, and why. At least
one entry must be a decision you later reversed. Say what changed your mind. It can be any entry
below, not necessarily the last one; add a **Later reversed:** line to whichever one it is.

## Decision 1: Django as a single server-rendered app

- **Chose:** Django with server-rendered templates, one app that serves both the pages and the data. SQLite on my laptop while building, PostgreSQL when deployed.
- **Rejected:** FastAPI + React (separate backend and frontend), and Flask + templates.
- **Why:** With a 12-hour budget, the time should go into the business rules (lifecycle, SLA clock, alerts, bulk actions), not plumbing. Django ships with what this app needs on day one: authentication with password hashing, an ORM with migrations, CSRF protection, an admin for inspecting data, and a test runner. A separate React frontend would mean two codebases, a token-based login, CORS and two deployments, all for an internal tool that doesn't need a single-page app. Flask is close to what I've used before, but login, migrations and CSRF would each be a separate extension to wire up and maintain. Python is also where I'm strongest, so keeping everything in one language lets me move faster and explain every layer.
- **Trade-off accepted:** Pages reload on navigation, so the UI is less "app-like" than a SPA. For a support queue that's fine. If a specific interaction needs to feel instant, a little JavaScript can be added to that page later.

## Decision 2: Percentage-based SLA warning window and active-time clock

- **Chose:** Measure the SLA clock as active handling time from creation (or reopening) until `Resolved` (or `Closed`), subtracting total time spent in `Pending`. Set priority targets to Urgent 1h, High 4h, Medium 8h, Low 24h, and trigger the warning state when 20% or less of the target time remains.
- **Rejected:** A fixed warning window (such as 1 hour before breach) and measuring only time-to-first-reply.
- **Why:** A fixed 1-hour warning window breaks for Urgent tickets that only have a 1-hour target, because they would be in warning from the moment they are created. A 20% window scales cleanly across all priorities (12 minutes for Urgent, 48 minutes for High, 1.6 hours for Medium, 4.8 hours for Low). Measuring active handling time minus `Pending` pauses matches the brief's rule that the clock pauses while waiting on the customer and resumes on a customer reply.

## Decision 3: Tying SLA alert acknowledgements to an `sla_cycle` counter

- **Chose:** Store an integer `sla_cycle` on each ticket (starting at `1` and incrementing each time a ticket is reopened from `Resolved` or `Closed`), and store `(ticket, sla_cycle)` on each alert acknowledgement.
- **Rejected:** Storing a single boolean `alert_acknowledged` flag on the ticket, or deleting old acknowledgement rows on reopen.
- **Why:** A boolean flag would permanently suppress future alerts after a ticket is reopened and breaches again, violating Goal 10. Deleting old acknowledgements would erase audit history. Keying acknowledgements to `sla_cycle` lets us keep the history of past acknowledgements while automatically surfacing a fresh alert if the ticket breaches again in a new cycle.

## Decision 4: Role boundaries for closing, archiving, and collaborators

- **Chose:** Only Supervisors can move tickets to `Closed` or archive/restore tickets; Agents can move their assigned or collaborated tickets up to `Resolved`. Both Supervisors and the ticket's primary assignee can add or remove collaborators.
- **Rejected:** Allowing Agents to close or archive their own tickets, or restricting collaborator management strictly to Supervisors.
- **Why:** The brief highlights that Supervisors close tickets and oversee the queue, so keeping `Closed` and archiving Supervisor-only establishes a clear review boundary while still letting Agents resolve work. Allowing primary assignees to bring in collaborators avoids bottlenecking day-to-day teamwork on a Supervisor.

## Decision 5: Explicit "From Customer" reply type without a customer login portal

- **Chose:** Keep authentication scoped to support staff (`Supervisor` and `Agent`), and add a reply kind distinguishing `Agent (customer-visible)`, `Agent (internal note)`, and `Customer reply` (logged by staff when the requester responds via email). Logging a `Customer reply` on a `Pending` ticket automatically transitions it to `Open` and resumes the SLA clock.
- **Rejected:** Building a third customer-facing login portal just to submit replies.
- **Why:** The brief defines two roles (`Supervisor` and `Agent`) and frames the app as an internal shared queue replacing a group email inbox. Adding a customer portal would add significant auth and UI scope outside the 12-hour budget without serving any of the 10 core goals.
- **Later reversed:** Initially, logging a `Customer reply` only auto-transitioned `Pending` tickets back to `Open` and left `Resolved` tickets untouched until someone clicked **Move to Open** manually. During review of the lifecycle rules, we realized that when a customer replies to a `Resolved` ticket saying the issue persists, leaving it in `Resolved` hides it from the active `Open` queue and keeps the SLA clock stopped. We updated `add_reply()` so a `Customer reply` on either `Pending` or `Resolved` automatically moves the ticket to `Open` (and starts a fresh `sla_cycle` when reopening from `Resolved`), while `Closed` still requires an explicit reopen inside the 7-day window.
