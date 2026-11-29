"""Core database models for Serviqo."""

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models
from django.utils import timezone

from tickets.constants import (
    HistoryEventType,
    ReplyKind,
    Role,
    TicketCategory,
    TicketPriority,
    TicketStatus,
)


class UserManager(BaseUserManager):
    """Custom manager for email-authenticated users."""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).lower()
        extra_fields.setdefault("role", Role.AGENT)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.SUPERVISOR)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Staff account using email + password with an explicit role."""

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=20, choices=Role.CHOICES, default=Role.AGENT, db_index=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name", "email"]

    def __str__(self):
        return f"{self.full_name} ({self.email})"

    @property
    def is_supervisor(self):
        return self.role == Role.SUPERVISOR

    @property
    def is_agent(self):
        return self.role == Role.AGENT


class Ticket(models.Model):
    """Support ticket with lifecycle state, assignment, and SLA clock fields."""

    subject = models.CharField(max_length=255)
    description = models.TextField()
    requester_name = models.CharField(max_length=150)
    requester_email = models.EmailField()

    priority = models.CharField(
        max_length=20,
        choices=TicketPriority.CHOICES,
        default=TicketPriority.MEDIUM,
        db_index=True,
    )
    category = models.CharField(
        max_length=20,
        choices=TicketCategory.CHOICES,
        default=TicketCategory.OTHER,
        db_index=True,
    )
    status = models.CharField(
        max_length=20,
        choices=TicketStatus.CHOICES,
        default=TicketStatus.NEW,
        db_index=True,
    )

    primary_assignee = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="assigned_tickets",
    )
    collaborators = models.ManyToManyField(
        User,
        through="TicketCollaborator",
        through_fields=("ticket", "user"),
        related_name="collaborating_tickets",
        blank=True,
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="created_tickets",
    )

    is_archived = models.BooleanField(default=False, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="archived_tickets",
    )

    # SLA clock fields: active handling time = elapsed since sla_started_at minus Pending pauses.
    sla_cycle = models.PositiveIntegerField(default=1)
    sla_started_at = models.DateTimeField(default=timezone.now)
    pending_started_at = models.DateTimeField(null=True, blank=True)
    total_pending_seconds = models.PositiveIntegerField(default=0)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [
            models.Index(fields=["is_archived", "status"]),
            models.Index(fields=["is_archived", "primary_assignee"]),
            models.Index(fields=["status", "priority"]),
        ]

    def __str__(self):
        return f"#{self.pk} {self.subject}"


class TicketCollaborator(models.Model):
    """Explicit join table preventing duplicate collaborators on a ticket."""

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="collaborator_links",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="ticket_collaborations",
    )
    added_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="added_collaborations",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "user"],
                name="uniq_ticket_collaborator",
            )
        ]

    def clean(self):
        if self.ticket_id and self.user_id and self.ticket.primary_assignee_id == self.user_id:
            raise ValidationError("The primary assignee cannot also be added as a collaborator.")

    def __str__(self):
        return f"Ticket #{self.ticket_id} - {self.user}"


class Reply(models.Model):
    """Reply or internal note attached to a single ticket."""

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="replies",
    )
    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="replies",
    )
    kind = models.CharField(
        max_length=20,
        choices=ReplyKind.CHOICES,
        default=ReplyKind.AGENT_PUBLIC,
        db_index=True,
    )
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name_plural = "Replies"

    def __str__(self):
        return f"Reply #{self.pk} on Ticket #{self.ticket_id} ({self.kind})"


class ImmutableHistoryQuerySet(models.QuerySet):
    """QuerySet that blocks bulk updates and deletes on audit history."""

    def update(self, **kwargs):
        raise PermissionDenied("TicketHistory entries are immutable and cannot be updated.")

    def delete(self):
        raise PermissionDenied("TicketHistory entries are immutable and cannot be deleted.")


class ImmutableHistoryManager(models.Manager):
    def get_queryset(self):
        return ImmutableHistoryQuerySet(self.model, using=self._db)


class TicketHistory(models.Model):
    """Append-only audit trail for ticket status, assignments, replies, and archiving."""

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="history_entries",
    )
    actor = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="history_actions",
    )
    event_type = models.CharField(
        max_length=30,
        choices=HistoryEventType.CHOICES,
        db_index=True,
    )
    old_value = models.CharField(max_length=255, blank=True, default="")
    new_value = models.CharField(max_length=255, blank=True, default="")
    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = ImmutableHistoryManager()

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name_plural = "Ticket histories"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionDenied("TicketHistory entries are immutable and cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("TicketHistory entries are immutable and cannot be deleted.")

    def __str__(self):
        return f"History #{self.pk} Ticket #{self.ticket_id}: {self.event_type}"


class SLAAcknowledgement(models.Model):
    """Records acknowledgement for one SLA breach cycle on a ticket."""

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="sla_acknowledgements",
    )
    sla_cycle = models.PositiveIntegerField()
    acknowledged_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="sla_acknowledgements",
    )
    acknowledged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "sla_cycle"],
                name="uniq_sla_ack_per_cycle",
            )
        ]

    def __str__(self):
        return f"Ack Ticket #{self.ticket_id} (cycle {self.sla_cycle})"
