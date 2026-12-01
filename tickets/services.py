"""Business rules, permissions, SLA clock math, and transactional mutations for Serviqo.

All ticket state changes, permission checks, and immutable history logging
flow through this module so rules are never duplicated or bypassed in views.
"""

from dataclasses import dataclass
from datetime import timedelta, timezone as dt_timezone
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.utils import timezone

from tickets.constants import (
    ALLOWED_STATUS_TRANSITIONS,
    CSV_FORMULA_PREFIXES,
    DASHBOARD_HISTORY_WEEKS,
    REOPEN_WINDOW,
    SLA_TARGETS,
    SLA_WARNING_REMAINING_RATIO,
    SUPERVISOR_ONLY_TARGET_STATUSES,
    HistoryEventType,
    ReplyKind,
    TicketPriority,
    TicketStatus,
)
from tickets.models import (
    Reply,
    SLAAcknowledgement,
    Ticket,
    TicketCollaborator,
    TicketHistory,
)


class BusinessRuleError(Exception):
    """Raised when an action violates a domain lifecycle or validation rule."""


@dataclass(frozen=True)
class SLAState:
    target_seconds: int
    active_seconds: int
    remaining_seconds: int
    status: str  # OK, WARNING, BREACHED, PAUSED, MET
    is_breached: bool
    is_warning: bool
    is_acknowledged: bool
    needs_alert: bool


# ---------------------------------------------------------------------------
# Visibility & Authorization Helpers
# ---------------------------------------------------------------------------


def visible_tickets_qs(user, include_archived=False):
    """Return the queryset of tickets the user is permitted to see."""
    qs = Ticket.objects.all()
    if not user.is_supervisor:
        qs = qs.filter(
            Q(primary_assignee=user) | Q(collaborator_links__user=user)
        ).distinct()
        # Agents never see archived tickets.
        qs = qs.filter(is_archived=False)
    elif not include_archived:
        qs = qs.filter(is_archived=False)
    return qs


def can_view_ticket(user, ticket):
    if ticket.is_archived:
        return user.is_supervisor
    if user.is_supervisor:
        return True
    if ticket.primary_assignee_id == user.id:
        return True
    return TicketCollaborator.objects.filter(ticket=ticket, user=user).exists()


def can_edit_ticket(user, ticket):
    return not ticket.is_archived and can_view_ticket(user, ticket)


def can_reply_to_ticket(user, ticket):
    return not ticket.is_archived and can_view_ticket(user, ticket)


def can_reassign_ticket(user, ticket):
    return user.is_supervisor and not ticket.is_archived


def can_manage_collaborators(user, ticket):
    if ticket.is_archived:
        return False
    return user.is_supervisor or ticket.primary_assignee_id == user.id


def can_archive_or_restore(user):
    return user.is_supervisor


def can_acknowledge_alert(user, ticket):
    if ticket.is_archived:
        return False
    return user.is_supervisor or ticket.primary_assignee_id == user.id


def _require(condition, message):
    if not condition:
        raise PermissionDenied(message)


# ---------------------------------------------------------------------------
# SLA Clock Calculation
# ---------------------------------------------------------------------------


def compute_sla_state(ticket, now=None, acknowledged_cycles=None):
    """Calculate active handling time, remaining time, and alert state.

    Active time = (stop_time - sla_started_at) - total_pending_seconds.
    While Pending, stop_time is pending_started_at so the clock is paused.
    While Resolved/Closed, stop_time is resolved_at (or closed_at).
    """
    if now is None:
        now = timezone.now()

    target_seconds = int(SLA_TARGETS[ticket.priority].total_seconds())

    if ticket.status in TicketStatus.DONE_STATUSES:
        stop_time = ticket.resolved_at or ticket.closed_at or now
    elif ticket.status == TicketStatus.PENDING and ticket.pending_started_at is not None:
        stop_time = ticket.pending_started_at
    else:
        stop_time = now

    elapsed = int((stop_time - ticket.sla_started_at).total_seconds())
    active_seconds = max(0, elapsed - ticket.total_pending_seconds)
    remaining_seconds = target_seconds - active_seconds

    is_breached = active_seconds > target_seconds
    warning_threshold = target_seconds * SLA_WARNING_REMAINING_RATIO
    is_running = ticket.status in (TicketStatus.NEW, TicketStatus.OPEN)
    is_warning = (not is_breached) and is_running and (remaining_seconds <= warning_threshold)

    if ticket.status in TicketStatus.DONE_STATUSES:
        status = "BREACHED" if is_breached else "MET"
    elif ticket.status == TicketStatus.PENDING:
        status = "BREACHED" if is_breached else "PAUSED"
    elif is_breached:
        status = "BREACHED"
    elif is_warning:
        status = "WARNING"
    else:
        status = "OK"

    if acknowledged_cycles is not None:
        is_acknowledged = (ticket.id, ticket.sla_cycle) in acknowledged_cycles
    else:
        is_acknowledged = SLAAcknowledgement.objects.filter(
            ticket=ticket,
            sla_cycle=ticket.sla_cycle,
        ).exists()

    needs_alert = (
        not ticket.is_archived
        and ticket.status in TicketStatus.ACTIVE_STATUSES
        and (is_breached or is_warning)
        and not is_acknowledged
    )

    return SLAState(
        target_seconds=target_seconds,
        active_seconds=active_seconds,
        remaining_seconds=remaining_seconds,
        status=status,
        is_breached=is_breached,
        is_warning=is_warning,
        is_acknowledged=is_acknowledged,
        needs_alert=needs_alert,
    )


# ---------------------------------------------------------------------------
# Transactional Mutations (each appends to TicketHistory)
# ---------------------------------------------------------------------------


@transaction.atomic
def create_ticket(
    *,
    actor,
    subject,
    description,
    requester_name,
    requester_email,
    priority,
    category,
    primary_assignee,
    now=None,
):
    if now is None:
        now = timezone.now()

    if not actor.is_supervisor and primary_assignee.id != actor.id:
        raise PermissionDenied("Agents may only assign newly created tickets to themselves.")

    ticket = Ticket.objects.create(
        subject=subject.strip(),
        description=description.strip(),
        requester_name=requester_name.strip(),
        requester_email=requester_email.strip().lower(),
        priority=priority,
        category=category,
        status=TicketStatus.NEW,
        primary_assignee=primary_assignee,
        created_by=actor,
        sla_started_at=now,
    )
    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.CREATED,
        new_value=TicketStatus.NEW,
        note=f"Assigned to {primary_assignee.full_name}",
    )
    return ticket


@transaction.atomic
def update_ticket(
    *,
    ticket,
    actor,
    subject,
    description,
    requester_name,
    requester_email,
    priority,
    category,
):
    _require(can_edit_ticket(actor, ticket), "You do not have permission to edit this ticket.")

    changes = []
    field_updates = {
        "subject": subject.strip(),
        "description": description.strip(),
        "requester_name": requester_name.strip(),
        "requester_email": requester_email.strip().lower(),
        "priority": priority,
        "category": category,
    }
    for field, new_val in field_updates.items():
        old_val = getattr(ticket, field)
        if old_val != new_val:
            changes.append(field)
            setattr(ticket, field, new_val)

    if not changes:
        return ticket

    ticket.save()
    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.EDITED,
        new_value=", ".join(changes),
        note=f"Updated fields: {', '.join(changes)}",
    )
    return ticket


@transaction.atomic
def change_ticket_status(*, ticket, actor, new_status, now=None):
    if now is None:
        now = timezone.now()

    _require(can_edit_ticket(actor, ticket), "You do not have permission to update this ticket.")

    old_status = ticket.status
    if new_status == old_status:
        raise BusinessRuleError(f"Ticket is already in {old_status} status.")

    allowed_next = ALLOWED_STATUS_TRANSITIONS.get(old_status, set())
    if new_status not in allowed_next:
        raise BusinessRuleError(
            f"Cannot transition from {old_status} to {new_status}."
        )

    if new_status in SUPERVISOR_ONLY_TARGET_STATUSES and not actor.is_supervisor:
        raise PermissionDenied("Only a Supervisor can close a ticket.")

    if old_status == TicketStatus.CLOSED and new_status == TicketStatus.OPEN:
        if ticket.closed_at is None or (now - ticket.closed_at) > REOPEN_WINDOW:
            raise BusinessRuleError(
                "The 7-day reopen window has expired; this closed ticket cannot be reopened."
            )

    # Update SLA clock fields according to the transition.
    if old_status == TicketStatus.PENDING and ticket.pending_started_at is not None:
        paused_seconds = max(0, int((now - ticket.pending_started_at).total_seconds()))
        ticket.total_pending_seconds += paused_seconds
        ticket.pending_started_at = None

    if new_status == TicketStatus.PENDING:
        ticket.pending_started_at = now
    elif new_status == TicketStatus.RESOLVED:
        ticket.resolved_at = now
    elif new_status == TicketStatus.CLOSED:
        if ticket.resolved_at is None:
            ticket.resolved_at = now
        ticket.closed_at = now
    elif old_status in TicketStatus.DONE_STATUSES and new_status == TicketStatus.OPEN:
        # Reopening starts a fresh SLA cycle so future breaches trigger fresh alerts.
        ticket.sla_cycle += 1
        ticket.sla_started_at = now
        ticket.pending_started_at = None
        ticket.total_pending_seconds = 0
        ticket.resolved_at = None
        ticket.closed_at = None

    ticket.status = new_status
    ticket.save()

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.STATUS_CHANGED,
        old_value=old_status,
        new_value=new_status,
    )
    return ticket


@transaction.atomic
def reassign_ticket(*, ticket, actor, new_assignee):
    _require(can_reassign_ticket(actor, ticket), "Only a Supervisor can reassign tickets.")

    old_assignee = ticket.primary_assignee
    if old_assignee.id == new_assignee.id:
        raise BusinessRuleError("Ticket is already assigned to this user.")

    # Primary assignee cannot also remain a collaborator.
    TicketCollaborator.objects.filter(ticket=ticket, user=new_assignee).delete()

    ticket.primary_assignee = new_assignee
    ticket.save()

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.REASSIGNED,
        old_value=old_assignee.full_name,
        new_value=new_assignee.full_name,
    )
    return ticket


@transaction.atomic
def add_collaborator(*, ticket, actor, collaborator_user):
    _require(
        can_manage_collaborators(actor, ticket),
        "Only a Supervisor or the primary assignee can manage collaborators.",
    )

    if collaborator_user.id == ticket.primary_assignee_id:
        raise BusinessRuleError("The primary assignee cannot be added as a collaborator.")

    try:
        link = TicketCollaborator.objects.create(
            ticket=ticket,
            user=collaborator_user,
            added_by=actor,
        )
    except IntegrityError as exc:
        raise BusinessRuleError("This user is already a collaborator on this ticket.") from exc

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.COLLABORATOR_ADDED,
        new_value=collaborator_user.full_name,
    )
    return link


@transaction.atomic
def remove_collaborator(*, ticket, actor, collaborator_user):
    _require(
        can_manage_collaborators(actor, ticket),
        "Only a Supervisor or the primary assignee can manage collaborators.",
    )

    deleted_count, _ = TicketCollaborator.objects.filter(
        ticket=ticket,
        user=collaborator_user,
    ).delete()
    if deleted_count == 0:
        raise BusinessRuleError("This user is not a collaborator on this ticket.")

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.COLLABORATOR_REMOVED,
        old_value=collaborator_user.full_name,
    )


@transaction.atomic
def add_reply(*, ticket, actor, kind, body, now=None):
    if now is None:
        now = timezone.now()

    _require(can_reply_to_ticket(actor, ticket), "You do not have permission to reply to this ticket.")

    cleaned_body = body.strip()
    if not cleaned_body:
        raise BusinessRuleError("Reply body cannot be empty.")

    reply = Reply.objects.create(
        ticket=ticket,
        author=actor,
        kind=kind,
        body=cleaned_body,
    )
    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.REPLY_ADDED,
        new_value=kind,
    )

    # A customer reply on a Pending or Resolved ticket automatically returns it to Open.
    # For Pending, this resumes the paused SLA clock; for Resolved, it starts a new SLA cycle.
    if kind == ReplyKind.CUSTOMER and ticket.status in (
        TicketStatus.PENDING,
        TicketStatus.RESOLVED,
    ):
        change_ticket_status(
            ticket=ticket,
            actor=actor,
            new_status=TicketStatus.OPEN,
            now=now,
        )

    return reply


@transaction.atomic
def archive_ticket(*, ticket, actor, now=None):
    if now is None:
        now = timezone.now()

    _require(can_archive_or_restore(actor), "Only a Supervisor can archive tickets.")
    if ticket.is_archived:
        raise BusinessRuleError("Ticket is already archived.")

    ticket.is_archived = True
    ticket.archived_at = now
    ticket.archived_by = actor
    ticket.save()

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.ARCHIVED,
        old_value="Active",
        new_value="Archived",
    )
    return ticket


@transaction.atomic
def restore_ticket(*, ticket, actor):
    _require(can_archive_or_restore(actor), "Only a Supervisor can restore tickets.")
    if not ticket.is_archived:
        raise BusinessRuleError("Ticket is not archived.")

    ticket.is_archived = False
    ticket.archived_at = None
    ticket.archived_by = None
    ticket.save()

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.RESTORED,
        old_value="Archived",
        new_value="Active",
    )
    return ticket


@transaction.atomic
def acknowledge_sla_alert(*, ticket, actor, now=None):
    _require(
        can_acknowledge_alert(actor, ticket),
        "You can only acknowledge SLA alerts for tickets assigned to you.",
    )

    sla = compute_sla_state(ticket, now=now)
    if not (sla.is_breached or sla.is_warning) or ticket.status not in TicketStatus.ACTIVE_STATUSES:
        raise BusinessRuleError("This ticket does not currently have an active SLA alert.")

    try:
        ack = SLAAcknowledgement.objects.create(
            ticket=ticket,
            sla_cycle=ticket.sla_cycle,
            acknowledged_by=actor,
        )
    except IntegrityError as exc:
        raise BusinessRuleError("This SLA alert has already been acknowledged for the current cycle.") from exc

    TicketHistory.objects.create(
        ticket=ticket,
        actor=actor,
        event_type=HistoryEventType.ALERT_ACKNOWLEDGED,
        new_value=f"Cycle {ticket.sla_cycle} ({sla.status})",
    )
    return ack


# ---------------------------------------------------------------------------
# Queue Search, Filtering, Sorting & CSV Safety
# ---------------------------------------------------------------------------


def filter_and_sort_tickets(user, params):
    """Build a server-side filtered and sorted Ticket queryset from query params.

    Returns (queryset, normalized_filters_dict).
    """
    include_archived = user.is_supervisor and params.get("archived") == "1"
    qs = visible_tickets_qs(user, include_archived=include_archived).select_related(
        "primary_assignee", "created_by"
    ).prefetch_related("collaborators")

    if include_archived:
        qs = qs.filter(is_archived=True)

    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(subject__icontains=q) | Q(description__icontains=q))

    status = (params.get("status") or "").strip()
    valid_statuses = {choice[0] for choice in TicketStatus.CHOICES}
    if status in valid_statuses:
        qs = qs.filter(status=status)
    else:
        status = ""

    priority = (params.get("priority") or "").strip()
    valid_priorities = {choice[0] for choice in TicketPriority.CHOICES}
    if priority in valid_priorities:
        qs = qs.filter(priority=priority)
    else:
        priority = ""

    category = (params.get("category") or "").strip()
    from tickets.constants import TicketCategory  # local import avoids circularity

    valid_categories = {choice[0] for choice in TicketCategory.CHOICES}
    if category in valid_categories:
        qs = qs.filter(category=category)
    else:
        category = ""

    assignee = (params.get("assignee") or "").strip()
    if assignee.isdigit():
        qs = qs.filter(primary_assignee_id=int(assignee))
    else:
        assignee = ""

    sort = (params.get("sort") or "-updated").strip()
    priority_rank = Case(
        When(priority=TicketPriority.URGENT, then=Value(1)),
        When(priority=TicketPriority.HIGH, then=Value(2)),
        When(priority=TicketPriority.MEDIUM, then=Value(3)),
        When(priority=TicketPriority.LOW, then=Value(4)),
        default=Value(5),
        output_field=IntegerField(),
    )
    sort_map = {
        "-updated": ("-updated_at", "-id"),
        "updated": ("updated_at", "id"),
        "-created": ("-created_at", "-id"),
        "created": ("created_at", "id"),
        "priority": ("priority_rank", "-updated_at"),
        "-priority": ("-priority_rank", "-updated_at"),
    }
    if sort not in sort_map:
        sort = "-updated"
    if "priority" in sort:
        qs = qs.annotate(priority_rank=priority_rank)
    qs = qs.order_by(*sort_map[sort])

    normalized = {
        "q": q,
        "status": status,
        "priority": priority,
        "category": category,
        "assignee": assignee,
        "sort": sort,
        "archived": "1" if include_archived else "",
    }
    return qs, normalized


def sanitize_csv_cell(value):
    """Neutralize spreadsheet formula injection (CWE-1236) on CSV string values."""
    text = "" if value is None else str(value)
    if text and text[0] in CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


# ---------------------------------------------------------------------------
# Dashboard Metrics & SLA Alerts
# ---------------------------------------------------------------------------


def _utc_week_start(dt):
    """Return Monday 00:00:00 UTC for the week containing dt."""
    utc_dt = (
        dt.astimezone(dt_timezone.utc)
        if timezone.is_aware(dt)
        else timezone.make_aware(dt, dt_timezone.utc)
    )
    monday = utc_dt - timedelta(days=utc_dt.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


def get_sla_alert_rows(user, now=None):
    """Return active tickets needing an SLA alert, sorted by severity."""
    if now is None:
        now = timezone.now()

    active_tickets = list(
        visible_tickets_qs(user)
        .filter(status__in=TicketStatus.ACTIVE_STATUSES)
        .select_related("primary_assignee")
    )
    if not active_tickets:
        return []

    ack_pairs = set(
        SLAAcknowledgement.objects.filter(
            ticket_id__in=[t.id for t in active_tickets]
        ).values_list("ticket_id", "sla_cycle")
    )

    rows = []
    for ticket in active_tickets:
        sla = compute_sla_state(ticket, now=now, acknowledged_cycles=ack_pairs)
        if sla.needs_alert:
            rows.append({"ticket": ticket, "sla": sla})

    # Breached first, then least remaining time.
    rows.sort(key=lambda r: (0 if r["sla"].is_breached else 1, r["sla"].remaining_seconds))
    return rows


def get_dashboard_metrics(user, now=None):
    """Compute real persisted dashboard counts, breakdowns, and 8-week chart data."""
    if now is None:
        now = timezone.now()

    # Materialize clean queryset without collaborator-join duplicates or Meta.ordering
    # polluting GROUP BY clauses in aggregate queries.
    base_qs = Ticket.objects.filter(id__in=visible_tickets_qs(user).values("id"))
    week_start = _utc_week_start(now)

    open_count = base_qs.filter(status=TicketStatus.OPEN).count()
    pending_count = base_qs.filter(status=TicketStatus.PENDING).count()
    resolved_this_week_count = base_qs.filter(
        resolved_at__isnull=False,
        resolved_at__gte=week_start,
    ).count()

    # Breached count across active tickets
    active_tickets = list(
        base_qs.filter(status__in=TicketStatus.ACTIVE_STATUSES).only(
            "id",
            "priority",
            "status",
            "is_archived",
            "sla_cycle",
            "sla_started_at",
            "pending_started_at",
            "total_pending_seconds",
            "resolved_at",
            "closed_at",
        )
    )
    breached_count = sum(1 for t in active_tickets if compute_sla_state(t, now=now).is_breached)

    # Breakdown by status (clear default Meta.ordering so GROUP BY is strictly on status)
    status_counts_raw = dict(
        base_qs.order_by().values_list("status").annotate(total=Count("id"))
    )
    total_tickets = sum(status_counts_raw.values())
    status_breakdown = [
        {
            "code": code,
            "label": label,
            "count": status_counts_raw.get(code, 0),
            "pct": int((status_counts_raw.get(code, 0) / total_tickets) * 100) if total_tickets else 0,
        }
        for code, label in TicketStatus.CHOICES
    ]

    # Breakdown by agent
    agent_breakdown = list(
        base_qs.values("primary_assignee__id", "primary_assignee__full_name")
        .annotate(total=Count("id"))
        .order_by("-total", "primary_assignee__full_name")
    )

    # Tickets resolved per week over the last 8 weeks (oldest -> newest)
    earliest_week = week_start - timedelta(weeks=DASHBOARD_HISTORY_WEEKS - 1)
    resolved_dates = list(
        base_qs.filter(resolved_at__isnull=False, resolved_at__gte=earliest_week)
        .values_list("resolved_at", flat=True)
    )
    week_buckets = {}
    for i in range(DASHBOARD_HISTORY_WEEKS):
        ws = earliest_week + timedelta(weeks=i)
        week_buckets[ws] = 0
    for dt in resolved_dates:
        ws = _utc_week_start(dt)
        if ws in week_buckets:
            week_buckets[ws] += 1

    max_weekly = max(week_buckets.values(), default=0)
    weekly_resolved = [
        {
            "week_label": ws.strftime("%b %d"),
            "count": count,
            "pct": int((count / max_weekly) * 100) if max_weekly else 0,
        }
        for ws, count in week_buckets.items()
    ]

    return {
        "total_tickets": total_tickets,
        "open_count": open_count,
        "pending_count": pending_count,
        "resolved_this_week_count": resolved_this_week_count,
        "breached_count": breached_count,
        "status_breakdown": status_breakdown,
        "agent_breakdown": agent_breakdown,
        "weekly_resolved": weekly_resolved,
    }
