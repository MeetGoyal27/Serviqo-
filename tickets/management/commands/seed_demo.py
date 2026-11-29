"""Seed realistic demo data for Serviqo."""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from tickets.constants import ReplyKind, Role, TicketCategory, TicketPriority, TicketStatus
from tickets.models import Ticket, User
from tickets.services import (
    add_collaborator,
    add_reply,
    archive_ticket,
    change_ticket_status,
    create_ticket,
)


class Command(BaseCommand):
    help = "Seed demo users, tickets, replies, collaborators, and SLA scenarios."

    def handle(self, *args, **options):
        sup, _ = User.objects.get_or_create(
            email="supervisor@serviqo.local",
            defaults={
                "full_name": "Samira Patel (Supervisor)",
                "role": Role.SUPERVISOR,
                "is_staff": True,
            },
        )
        sup.set_password("ServiqoSup123!")
        sup.save()

        agent1, _ = User.objects.get_or_create(
            email="alex@serviqo.local",
            defaults={
                "full_name": "Alex Rivera",
                "role": Role.AGENT,
            },
        )
        agent1.set_password("ServiqoAgent123!")
        agent1.save()

        agent2, _ = User.objects.get_or_create(
            email="blake@serviqo.local",
            defaults={
                "full_name": "Blake Chen",
                "role": Role.AGENT,
            },
        )
        agent2.set_password("ServiqoAgent123!")
        agent2.save()

        if Ticket.objects.exists():
            self.stdout.write(self.style.WARNING("Tickets already exist; skipping ticket seed."))
            return

        now = timezone.now()

        # 1. Breached Urgent ticket (assigned to Alex, Blake collaborating)
        t1 = create_ticket(
            actor=sup,
            subject="Production checkout returns 502 Bad Gateway",
            description="Customers in EU-West cannot complete card payments since 09:00 UTC.",
            requester_name="Elena Rostova",
            requester_email="elena@acme-retail.example",
            priority=TicketPriority.URGENT,
            category=TicketCategory.BUG,
            primary_assignee=agent1,
            now=now - timedelta(hours=2),
        )
        change_ticket_status(ticket=t1, actor=agent1, new_status=TicketStatus.OPEN, now=now - timedelta(hours=1, minutes=50))
        add_collaborator(ticket=t1, actor=sup, collaborator_user=agent2)
        add_reply(
            ticket=t1,
            actor=agent1,
            kind=ReplyKind.AGENT_INTERNAL,
            body="Gateway logs show TLS handshake timeouts on EU worker-3.",
            now=now - timedelta(hours=1, minutes=40),
        )
        add_reply(
            ticket=t1,
            actor=agent1,
            kind=ReplyKind.AGENT_PUBLIC,
            body="We have identified the EU payment gateway issue and are rolling out a fix now.",
            now=now - timedelta(hours=1, minutes=30),
        )

        # 2. Warning-window High ticket (4h target, 3h30m elapsed -> 30m left <= 20%)
        t2 = create_ticket(
            actor=sup,
            subject="SSO SAML login loop for Okta users",
            description="New hires redirected back to /login after Okta assertion.",
            requester_name="Marcus Vance",
            requester_email="mvance@northstar.example",
            priority=TicketPriority.HIGH,
            category=TicketCategory.ACCOUNT,
            primary_assignee=agent2,
            now=now - timedelta(hours=3, minutes=30),
        )
        change_ticket_status(ticket=t2, actor=agent2, new_status=TicketStatus.OPEN, now=now - timedelta(hours=3, minutes=20))

        # 3. Pending ticket (clock paused while waiting on customer)
        t3 = create_ticket(
            actor=agent1,
            subject="Need VAT number added to annual invoice",
            description="Customer asked to update billing PDF with EU VAT ID.",
            requester_name="Lukas Weber",
            requester_email="lukas@weber-gmbh.example",
            priority=TicketPriority.MEDIUM,
            category=TicketCategory.BILLING,
            primary_assignee=agent1,
            now=now - timedelta(hours=6),
        )
        change_ticket_status(ticket=t3, actor=agent1, new_status=TicketStatus.OPEN, now=now - timedelta(hours=5, minutes=45))
        add_reply(
            ticket=t3,
            actor=agent1,
            kind=ReplyKind.AGENT_PUBLIC,
            body="Could you share your registered VAT ID so we can reissue the invoice?",
            now=now - timedelta(hours=5),
        )
        change_ticket_status(ticket=t3, actor=agent1, new_status=TicketStatus.PENDING, now=now - timedelta(hours=5))

        # 4. New unassigned-action ticket
        create_ticket(
            actor=sup,
            subject="Add dark mode option to settings",
            description="Feature request from enterprise design team.",
            requester_name="Priya Nair",
            requester_email="priya@pixelcraft.example",
            priority=TicketPriority.LOW,
            category=TicketCategory.FEATURE,
            primary_assignee=agent2,
            now=now - timedelta(hours=1),
        )

        # 5. Historical resolved & closed tickets across the last 8 weeks for dashboard chart
        weekly_samples = [
            (0, "Refund duplicate charge on order #4412", TicketPriority.HIGH, TicketCategory.BILLING, agent1, True),
            (0, "Two-factor SMS delayed by 10 minutes", TicketPriority.MEDIUM, TicketCategory.ACCOUNT, agent2, False),
            (1, "CSV export encoding issue with umlauts", TicketPriority.MEDIUM, TicketCategory.BUG, agent1, True),
            (2, "Upgrade seat count from 25 to 50", TicketPriority.LOW, TicketCategory.BILLING, agent2, True),
            (3, "Webhook signature verification failing", TicketPriority.URGENT, TicketCategory.BUG, agent1, True),
            (4, "Reset locked admin account", TicketPriority.HIGH, TicketCategory.ACCOUNT, agent2, True),
            (5, "Clarify API rate limit headers", TicketPriority.LOW, TicketCategory.OTHER, agent1, True),
            (6, "Invoice PDF missing company address", TicketPriority.MEDIUM, TicketCategory.BILLING, agent2, True),
            (7, "Safari layout overlap on billing page", TicketPriority.MEDIUM, TicketCategory.BUG, agent1, True),
        ]
        for weeks_ago, subj, prio, cat, assignee, close_it in weekly_samples:
            created_at = now - timedelta(weeks=weeks_ago, days=1, hours=3)
            t = create_ticket(
                actor=sup,
                subject=subj,
                description=f"Demo historical ticket: {subj}",
                requester_name="Demo Customer",
                requester_email="customer@example.com",
                priority=prio,
                category=cat,
                primary_assignee=assignee,
                now=created_at,
            )
            change_ticket_status(ticket=t, actor=assignee, new_status=TicketStatus.OPEN, now=created_at + timedelta(minutes=10))
            change_ticket_status(ticket=t, actor=assignee, new_status=TicketStatus.RESOLVED, now=created_at + timedelta(minutes=45))
            if close_it:
                change_ticket_status(ticket=t, actor=sup, new_status=TicketStatus.CLOSED, now=created_at + timedelta(hours=1))

        # 6. One archived ticket to demonstrate archive exclusion from default queue
        t_arch = create_ticket(
            actor=sup,
            subject="Duplicate test ticket from onboarding",
            description="Created during initial inbox migration test.",
            requester_name="Internal QA",
            requester_email="qa@serviqo.local",
            priority=TicketPriority.LOW,
            category=TicketCategory.OTHER,
            primary_assignee=agent1,
            now=now - timedelta(days=3),
        )
        archive_ticket(ticket=t_arch, actor=sup, now=now - timedelta(days=2))

        self.stdout.write(self.style.SUCCESS("Seeded demo users and 14 realistic tickets."))
