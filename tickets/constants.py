"""Centralised business rules and constants for Serviqo.

All open product decisions (transitions, reopen window, SLA targets,
warning threshold, and role boundaries) live here so they are never
scattered or duplicated across views, models, and templates.
"""

from datetime import timedelta


class Role:
    SUPERVISOR = "SUPERVISOR"
    AGENT = "AGENT"

    CHOICES = [
        (SUPERVISOR, "Supervisor"),
        (AGENT, "Agent"),
    ]


class TicketStatus:
    NEW = "NEW"
    OPEN = "OPEN"
    PENDING = "PENDING"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"

    CHOICES = [
        (NEW, "New"),
        (OPEN, "Open"),
        (PENDING, "Pending"),
        (RESOLVED, "Resolved"),
        (CLOSED, "Closed"),
    ]

    ACTIVE_STATUSES = (NEW, OPEN, PENDING)
    DONE_STATUSES = (RESOLVED, CLOSED)


class TicketPriority:
    URGENT = "URGENT"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

    CHOICES = [
        (URGENT, "Urgent"),
        (HIGH, "High"),
        (MEDIUM, "Medium"),
        (LOW, "Low"),
    ]

    # Numeric rank for deterministic database sorting (lower = higher urgency)
    SORT_ORDER = {
        URGENT: 1,
        HIGH: 2,
        MEDIUM: 3,
        LOW: 4,
    }


class TicketCategory:
    BILLING = "BILLING"
    BUG = "BUG"
    ACCOUNT = "ACCOUNT"
    FEATURE = "FEATURE"
    OTHER = "OTHER"

    CHOICES = [
        (BILLING, "Billing"),
        (BUG, "Bug"),
        (ACCOUNT, "Account"),
        (FEATURE, "Feature Request"),
        (OTHER, "Other"),
    ]


class ReplyKind:
    AGENT_PUBLIC = "AGENT_PUBLIC"
    AGENT_INTERNAL = "AGENT_INTERNAL"
    CUSTOMER = "CUSTOMER"

    CHOICES = [
        (AGENT_PUBLIC, "Agent Reply (Customer-visible)"),
        (AGENT_INTERNAL, "Internal Note (Staff only)"),
        (CUSTOMER, "Customer Reply"),
    ]


class HistoryEventType:
    CREATED = "CREATED"
    EDITED = "EDITED"
    STATUS_CHANGED = "STATUS_CHANGED"
    REASSIGNED = "REASSIGNED"
    COLLABORATOR_ADDED = "COLLABORATOR_ADDED"
    COLLABORATOR_REMOVED = "COLLABORATOR_REMOVED"
    REPLY_ADDED = "REPLY_ADDED"
    ARCHIVED = "ARCHIVED"
    RESTORED = "RESTORED"
    ALERT_ACKNOWLEDGED = "ALERT_ACKNOWLEDGED"

    CHOICES = [
        (CREATED, "Ticket Created"),
        (EDITED, "Ticket Edited"),
        (STATUS_CHANGED, "Status Changed"),
        (REASSIGNED, "Primary Assignee Changed"),
        (COLLABORATOR_ADDED, "Collaborator Added"),
        (COLLABORATOR_REMOVED, "Collaborator Removed"),
        (REPLY_ADDED, "Reply Added"),
        (ARCHIVED, "Ticket Archived"),
        (RESTORED, "Ticket Restored"),
        (ALERT_ACKNOWLEDGED, "SLA Alert Acknowledged"),
    ]


# Allowed lifecycle transitions: current_status -> set of valid next statuses.
# Any transition not listed here is rejected with a clear explanation.
ALLOWED_STATUS_TRANSITIONS = {
    TicketStatus.NEW: {TicketStatus.OPEN},
    TicketStatus.OPEN: {TicketStatus.PENDING, TicketStatus.RESOLVED, TicketStatus.CLOSED},
    TicketStatus.PENDING: {TicketStatus.OPEN, TicketStatus.RESOLVED, TicketStatus.CLOSED},
    TicketStatus.RESOLVED: {TicketStatus.OPEN, TicketStatus.CLOSED},
    TicketStatus.CLOSED: {TicketStatus.OPEN},  # Also gated by REOPEN_WINDOW
}

# Statuses that only a Supervisor may transition a ticket into.
SUPERVISOR_ONLY_TARGET_STATUSES = {
    TicketStatus.CLOSED,
}

# Fixed window after closure during which a Closed ticket may be reopened.
REOPEN_WINDOW = timedelta(days=7)

# Priority-based active handling time targets (excluding time spent in Pending).
SLA_TARGETS = {
    TicketPriority.URGENT: timedelta(hours=1),
    TicketPriority.HIGH: timedelta(hours=4),
    TicketPriority.MEDIUM: timedelta(hours=8),
    TicketPriority.LOW: timedelta(hours=24),
}

# Trigger SLA warning when remaining active time is <= 20% of the target.
SLA_WARNING_REMAINING_RATIO = 0.20

# Dashboard week boundary: Monday 00:00 UTC.
WEEK_START_ISO_WEEKDAY = 1  # Monday (1..7)
DASHBOARD_HISTORY_WEEKS = 8

# Queue pagination default
DEFAULT_PAGE_SIZE = 20

# Spreadsheet formula injection prefixes for CSV export sanitisation
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
