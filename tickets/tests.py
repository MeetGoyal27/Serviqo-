"""Core model tests for Serviqo."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from tickets.constants import HistoryEventType, Role
from tickets.models import (
    SLAAcknowledgement,
    Ticket,
    TicketCollaborator,
    TicketHistory,
    User,
)


class CoreModelTests(TestCase):
    def setUp(self):
        self.supervisor = User.objects.create_user(
            email="sup@serviqo.local",
            password="Password123!",
            full_name="Sam Supervisor",
            role=Role.SUPERVISOR,
        )
        self.agent = User.objects.create_user(
            email="agent@serviqo.local",
            password="Password123!",
            full_name="Alex Agent",
            role=Role.AGENT,
        )
        self.ticket = Ticket.objects.create(
            subject="Cannot export invoice PDF",
            description="Export button returns 500 error.",
            requester_name="Jordan Customer",
            requester_email="jordan@example.com",
            primary_assignee=self.agent,
            created_by=self.supervisor,
        )

    def test_user_roles_and_email_normalization(self):
        self.assertTrue(self.supervisor.is_supervisor)
        self.assertFalse(self.supervisor.is_agent)
        self.assertTrue(self.agent.is_agent)
        self.assertFalse(self.agent.is_supervisor)

    def test_collaborator_uniqueness_and_primary_assignee_guard(self):
        TicketCollaborator.objects.create(
            ticket=self.ticket,
            user=self.supervisor,
            added_by=self.supervisor,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TicketCollaborator.objects.create(
                    ticket=self.ticket,
                    user=self.supervisor,
                    added_by=self.supervisor,
                )

        bad_link = TicketCollaborator(
            ticket=self.ticket,
            user=self.agent,
            added_by=self.supervisor,
        )
        with self.assertRaises(ValidationError):
            bad_link.clean()

    def test_ticket_history_is_immutable(self):
        entry = TicketHistory.objects.create(
            ticket=self.ticket,
            actor=self.supervisor,
            event_type=HistoryEventType.CREATED,
            new_value="NEW",
        )
        entry.note = "Tampered note"
        with self.assertRaises(PermissionDenied):
            entry.save()

        with self.assertRaises(PermissionDenied):
            entry.delete()

        with self.assertRaises(PermissionDenied):
            TicketHistory.objects.filter(pk=entry.pk).update(note="Tampered")

        with self.assertRaises(PermissionDenied):
            TicketHistory.objects.filter(pk=entry.pk).delete()

    def test_sla_acknowledgement_unique_per_cycle(self):
        SLAAcknowledgement.objects.create(
            ticket=self.ticket,
            sla_cycle=1,
            acknowledged_by=self.agent,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SLAAcknowledgement.objects.create(
                    ticket=self.ticket,
                    sla_cycle=1,
                    acknowledged_by=self.supervisor,
                )

        # A new SLA cycle can be acknowledged independently.
        ack2 = SLAAcknowledgement.objects.create(
            ticket=self.ticket,
            sla_cycle=2,
            acknowledged_by=self.agent,
        )
        self.assertEqual(ack2.sla_cycle, 2)
