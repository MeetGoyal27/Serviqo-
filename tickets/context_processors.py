"""Template context processors for Serviqo."""

from tickets.constants import TicketStatus
from tickets.models import SLAAcknowledgement
from tickets.services import compute_sla_state, visible_tickets_qs


def nav_alerts_context(request):
    """Provide the live SLA alert badge count for authenticated staff."""
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {"nav_alert_count": 0}

    active_tickets = list(
        visible_tickets_qs(request.user)
        .filter(status__in=TicketStatus.ACTIVE_STATUSES)
        .only(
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
    if not active_tickets:
        return {"nav_alert_count": 0}

    ack_pairs = set(
        SLAAcknowledgement.objects.filter(
            ticket_id__in=[t.id for t in active_tickets]
        ).values_list("ticket_id", "sla_cycle")
    )
    count = sum(
        1
        for t in active_tickets
        if compute_sla_state(t, acknowledged_cycles=ack_pairs).needs_alert
    )
    return {"nav_alert_count": count}
