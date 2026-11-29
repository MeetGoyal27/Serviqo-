# Plan

Answer each of these, in your own words.

## How did you break the work into sessions?

Roughly 12 hours over five short sessions (28 Nov – 3 Dec):

1. Understand the brief, choose the stack, set up the repo, settle the open business rules and the schema.
2. Authentication and roles, tickets, replies, and a first deployment.
3. Ticket lifecycle with the SLA clock, collaborators, and the history timeline.
4. Queue search and filters, bulk actions and CSV export, dashboard, SLA alerts.
5. Demo data, final deployment, docs and submission.

## What order did you build in, and why that order?

Authentication and roles first, since every other feature depends on who the user is and what they can touch. Then the core data (tickets and replies), then the lifecycle and SLA logic, which is the hardest part and needs the most testing time. Queue, dashboard and alerts come after, because they mostly read data that already exists. Deploying early keeps hosting issues off the last day.

## What did you estimate versus what it actually took?

_To be filled in as the work progresses._

## What did you cut when you ran short?

_To be filled in as the work progresses._
