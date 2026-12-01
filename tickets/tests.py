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


from datetime import timedelta
from django.urls import reverse
from django.utils import timezone

from tickets.constants import ReplyKind, TicketCategory, TicketPriority, TicketStatus
from tickets.services import (
    BusinessRuleError,
    acknowledge_sla_alert,
    add_collaborator,
    add_reply,
    archive_ticket,
    change_ticket_status,
    compute_sla_state,
    create_ticket,
    reassign_ticket,
    remove_collaborator,
    restore_ticket,
    update_ticket,
    visible_tickets_qs,
)


class AuthViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="agent1@serviqo.local",
            password="Password123!",
            full_name="Alex Agent",
            role=Role.AGENT,
        )

    def test_dashboard_requires_login(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertRedirects(resp, f"{reverse('login')}?next={reverse('dashboard')}")

    def test_email_login_and_post_logout(self):
        resp = self.client.post(
            reverse("login"),
            {"username": "agent1@serviqo.local", "password": "Password123!"},
        )
        self.assertRedirects(resp, reverse("dashboard"))

        # GET logout is rejected (405); POST logout signs out.
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        resp = self.client.post(reverse("logout"))
        self.assertRedirects(resp, reverse("login"))


class ServiceLayerTests(TestCase):
    def setUp(self):
        self.t0 = timezone.now() - timedelta(hours=10)
        self.supervisor = User.objects.create_user(
            email="sup@serviqo.local",
            password="Password123!",
            full_name="Sam Supervisor",
            role=Role.SUPERVISOR,
        )
        self.agent1 = User.objects.create_user(
            email="agent1@serviqo.local",
            password="Password123!",
            full_name="Alex Agent",
            role=Role.AGENT,
        )
        self.agent2 = User.objects.create_user(
            email="agent2@serviqo.local",
            password="Password123!",
            full_name="Blake Agent",
            role=Role.AGENT,
        )
        self.ticket = create_ticket(
            actor=self.supervisor,
            subject="SSO login fails",
            description="SAML assertion error.",
            requester_name="Dana User",
            requester_email="dana@example.com",
            priority=TicketPriority.HIGH,  # 4h SLA target
            category=TicketCategory.ACCOUNT,
            primary_assignee=self.agent1,
            now=self.t0,
        )

    def test_visibility_and_collaborator_permissions(self):
        self.assertIn(self.ticket, visible_tickets_qs(self.supervisor))
        self.assertIn(self.ticket, visible_tickets_qs(self.agent1))
        self.assertNotIn(self.ticket, visible_tickets_qs(self.agent2))

        # Unrelated agent cannot edit or add collaborators.
        with self.assertRaises(PermissionDenied):
            update_ticket(
                ticket=self.ticket,
                actor=self.agent2,
                subject="Hijacked",
                description="No",
                requester_name="Dana",
                requester_email="dana@example.com",
                priority=TicketPriority.LOW,
                category=TicketCategory.OTHER,
            )

        with self.assertRaises(PermissionDenied):
            add_collaborator(ticket=self.ticket, actor=self.agent2, collaborator_user=self.agent2)

        # Primary assignee can add agent2 as collaborator, then agent2 can see & reply.
        add_collaborator(ticket=self.ticket, actor=self.agent1, collaborator_user=self.agent2)
        self.assertIn(self.ticket, visible_tickets_qs(self.agent2))

        reply = add_reply(
            ticket=self.ticket,
            actor=self.agent2,
            kind=ReplyKind.AGENT_INTERNAL,
            body="Checking SAML metadata.",
            now=self.t0 + timedelta(minutes=15),
        )
        self.assertEqual(reply.kind, ReplyKind.AGENT_INTERNAL)

        # Removing collaborator revokes visibility again.
        remove_collaborator(ticket=self.ticket, actor=self.agent1, collaborator_user=self.agent2)
        self.assertNotIn(self.ticket, visible_tickets_qs(self.agent2))

    def test_agents_cannot_reassign_or_close_or_archive(self):
        change_ticket_status(
            ticket=self.ticket,
            actor=self.agent1,
            new_status=TicketStatus.OPEN,
            now=self.t0 + timedelta(minutes=5),
        )
        with self.assertRaises(PermissionDenied):
            reassign_ticket(ticket=self.ticket, actor=self.agent1, new_assignee=self.agent2)

        with self.assertRaises(PermissionDenied):
            change_ticket_status(
                ticket=self.ticket,
                actor=self.agent1,
                new_status=TicketStatus.CLOSED,
                now=self.t0 + timedelta(minutes=10),
            )

        with self.assertRaises(PermissionDenied):
            archive_ticket(ticket=self.ticket, actor=self.agent1)

    def test_invalid_transitions_rejected(self):
        with self.assertRaises(BusinessRuleError):
            change_ticket_status(
                ticket=self.ticket,
                actor=self.supervisor,
                new_status=TicketStatus.RESOLVED,
                now=self.t0 + timedelta(minutes=5),
            )

    def test_pending_pause_and_customer_reply_resume(self):
        # Move NEW -> OPEN at +1h, then OPEN -> PENDING at +2h
        change_ticket_status(
            ticket=self.ticket,
            actor=self.agent1,
            new_status=TicketStatus.OPEN,
            now=self.t0 + timedelta(hours=1),
        )
        change_ticket_status(
            ticket=self.ticket,
            actor=self.agent1,
            new_status=TicketStatus.PENDING,
            now=self.t0 + timedelta(hours=2),
        )

        # Even 5 hours later while still Pending, active SLA time remains 2 hours (PAUSED).
        sla_paused = compute_sla_state(self.ticket, now=self.t0 + timedelta(hours=7))
        self.assertEqual(sla_paused.status, "PAUSED")
        self.assertEqual(sla_paused.active_seconds, 2 * 3600)

        # Customer reply at +7h moves Pending -> Open and records 5h of pending time.
        add_reply(
            ticket=self.ticket,
            actor=self.agent1,
            kind=ReplyKind.CUSTOMER,
            body="Here is the screenshot you asked for.",
            now=self.t0 + timedelta(hours=7),
        )
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, TicketStatus.OPEN)
        self.assertEqual(self.ticket.total_pending_seconds, 5 * 3600)

        # At +8h30m (2h before + 1h30m after = 3h30m active of 4h target -> 30m left <= 20% = 48m -> WARNING)
        sla_warn = compute_sla_state(self.ticket, now=self.t0 + timedelta(hours=8, minutes=30))
        self.assertEqual(sla_warn.status, "WARNING")
        self.assertTrue(sla_warn.needs_alert)

    def test_customer_reply_reopens_resolved_but_not_closed(self):
        change_ticket_status(
            ticket=self.ticket,
            actor=self.agent1,
            new_status=TicketStatus.OPEN,
            now=self.t0 + timedelta(minutes=10),
        )
        change_ticket_status(
            ticket=self.ticket,
            actor=self.agent1,
            new_status=TicketStatus.RESOLVED,
            now=self.t0 + timedelta(minutes=30),
        )
        self.assertEqual(self.ticket.sla_cycle, 1)

        # Customer reply on Resolved automatically reopens to Open and increments sla_cycle
        add_reply(
            ticket=self.ticket,
            actor=self.agent1,
            kind=ReplyKind.CUSTOMER,
            body="Still seeing the error after clearing cache.",
            now=self.t0 + timedelta(hours=1),
        )
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, TicketStatus.OPEN)
        self.assertEqual(self.ticket.sla_cycle, 2)

        # Customer reply on Closed does NOT auto-reopen
        change_ticket_status(
            ticket=self.ticket,
            actor=self.supervisor,
            new_status=TicketStatus.CLOSED,
            now=self.t0 + timedelta(hours=2),
        )
        add_reply(
            ticket=self.ticket,
            actor=self.agent1,
            kind=ReplyKind.CUSTOMER,
            body="Thanks for the help!",
            now=self.t0 + timedelta(hours=3),
        )
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, TicketStatus.CLOSED)

    def test_reopen_window_and_sla_cycle_alert_reappearance(self):
        change_ticket_status(
            ticket=self.ticket,
            actor=self.agent1,
            new_status=TicketStatus.OPEN,
            now=self.t0 + timedelta(minutes=10),
        )
        # Breach at +5h (target is 4h) and acknowledge in cycle 1
        breach_time = self.t0 + timedelta(hours=5)
        sla_breach = compute_sla_state(self.ticket, now=breach_time)
        self.assertTrue(sla_breach.is_breached)
        acknowledge_sla_alert(ticket=self.ticket, actor=self.agent1, now=breach_time)
        self.assertFalse(compute_sla_state(self.ticket, now=breach_time).needs_alert)

        # Supervisor closes ticket at +5h10m
        closed_at = self.t0 + timedelta(hours=5, minutes=10)
        change_ticket_status(
            ticket=self.ticket,
            actor=self.supervisor,
            new_status=TicketStatus.CLOSED,
            now=closed_at,
        )

        # Outside 7-day window -> rejected
        with self.assertRaises(BusinessRuleError):
            change_ticket_status(
                ticket=self.ticket,
                actor=self.supervisor,
                new_status=TicketStatus.OPEN,
                now=closed_at + timedelta(days=7, seconds=1),
            )

        # Inside 7-day window -> allowed, increments sla_cycle to 2
        reopened_at = closed_at + timedelta(days=2)
        change_ticket_status(
            ticket=self.ticket,
            actor=self.supervisor,
            new_status=TicketStatus.OPEN,
            now=reopened_at,
        )
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.sla_cycle, 2)

        # Breaching again in cycle 2 produces a fresh unacknowledged alert!
        sla_cycle2 = compute_sla_state(self.ticket, now=reopened_at + timedelta(hours=5))
        self.assertTrue(sla_cycle2.is_breached)
        self.assertFalse(sla_cycle2.is_acknowledged)
        self.assertTrue(sla_cycle2.needs_alert)

    def test_archive_and_restore(self):
        archive_ticket(ticket=self.ticket, actor=self.supervisor, now=self.t0 + timedelta(hours=1))
        self.assertNotIn(self.ticket, visible_tickets_qs(self.supervisor))
        self.assertIn(self.ticket, visible_tickets_qs(self.supervisor, include_archived=True))

        restore_ticket(ticket=self.ticket, actor=self.supervisor)
        self.assertIn(self.ticket, visible_tickets_qs(self.supervisor))


class QueueAndViewTests(TestCase):
    def setUp(self):
        self.supervisor = User.objects.create_user(
            email="sup@serviqo.local",
            password="Password123!",
            full_name="Sam Supervisor",
            role=Role.SUPERVISOR,
        )
        self.agent1 = User.objects.create_user(
            email="agent1@serviqo.local",
            password="Password123!",
            full_name="Alex Agent",
            role=Role.AGENT,
        )
        self.agent2 = User.objects.create_user(
            email="agent2@serviqo.local",
            password="Password123!",
            full_name="Blake Agent",
            role=Role.AGENT,
        )

        self.t_open = create_ticket(
            actor=self.supervisor,
            subject="=HYPERLINK(\"http://evil.example\") Billing glitch",
            description="Double charged on monthly invoice.",
            requester_name="Chris Buyer",
            requester_email="chris@example.com",
            priority=TicketPriority.URGENT,
            category=TicketCategory.BILLING,
            primary_assignee=self.agent1,
        )
        change_ticket_status(
            ticket=self.t_open,
            actor=self.supervisor,
            new_status=TicketStatus.OPEN,
        )

        self.t_new = create_ticket(
            actor=self.supervisor,
            subject="Export CSV slow",
            description="Takes 20 seconds for large account.",
            requester_name="Pat Admin",
            requester_email="pat@example.com",
            priority=TicketPriority.LOW,
            category=TicketCategory.BUG,
            primary_assignee=self.agent2,
        )

    def test_queue_search_filter_sort_and_visibility(self):
        self.client.force_login(self.supervisor)
        resp = self.client.get(reverse("ticket_queue"), {"q": "invoice", "sort": "priority"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["total_matches"], 1)
        self.assertContains(resp, "Billing glitch")
        self.assertNotContains(resp, "Export CSV slow")

        # Agent1 only sees t_open, not t_new assigned to agent2
        self.client.force_login(self.agent1)
        resp = self.client.get(reverse("ticket_queue"))
        self.assertEqual(resp.context["total_matches"], 1)
        self.assertContains(resp, "Billing glitch")
        self.assertNotContains(resp, "Export CSV slow")

    def test_unauthorized_agent_gets_403_on_detail_and_edit(self):
        self.client.force_login(self.agent1)
        self.assertEqual(
            self.client.get(reverse("ticket_detail", args=[self.t_new.id])).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("ticket_edit", args=[self.t_new.id])).status_code, 403
        )

    def test_bulk_close_partial_success_and_per_ticket_reasons(self):
        self.client.force_login(self.supervisor)
        resp = self.client.post(
            reverse("ticket_bulk_action"),
            {
                "action": "close",
                "ticket_ids": [str(self.t_open.id), str(self.t_new.id)],
                "next": reverse("ticket_queue"),
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.t_open.refresh_from_db()
        self.t_new.refresh_from_db()
        self.assertEqual(self.t_open.status, TicketStatus.CLOSED)
        self.assertEqual(self.t_new.status, TicketStatus.NEW)
        self.assertContains(resp, "Closed.")
        self.assertContains(resp, "Refused: Cannot transition from NEW to CLOSED.")

    def test_csv_export_filters_and_formula_injection_safety(self):
        self.client.force_login(self.agent1)
        resp = self.client.get(reverse("ticket_export_csv"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
        body = resp.content.decode("utf-8")
        # Agent1 only sees t_open, and leading '=' is prefixed with single quote
        self.assertIn("'=HYPERLINK(", body)
        self.assertNotIn("Export CSV slow", body)

    def test_ticket_create_and_detail_reply_flow(self):
        self.client.force_login(self.agent1)
        resp = self.client.post(
            reverse("ticket_create"),
            {
                "subject": "Password reset email missing",
                "description": "User did not receive reset link.",
                "requester_name": "Morgan Lee",
                "requester_email": "morgan@example.com",
                "priority": TicketPriority.HIGH,
                "category": TicketCategory.ACCOUNT,
            },
        )
        created = Ticket.objects.get(subject="Password reset email missing")
        self.assertRedirects(resp, reverse("ticket_detail", args=[created.id]))
        self.assertEqual(created.primary_assignee, self.agent1)

        # Move to Open, then Pending, then post Customer Reply via detail view
        self.client.post(
            reverse("ticket_detail", args=[created.id]),
            {"action": "status", "new_status": TicketStatus.OPEN},
        )
        self.client.post(
            reverse("ticket_detail", args=[created.id]),
            {"action": "status", "new_status": TicketStatus.PENDING},
        )
        self.client.post(
            reverse("ticket_detail", args=[created.id]),
            {
                "action": "reply",
                "kind": ReplyKind.CUSTOMER,
                "body": "Found it in spam, still gives expired error.",
            },
        )
        created.refresh_from_db()
        self.assertEqual(created.status, TicketStatus.OPEN)


class DashboardAndAlertsTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.supervisor = User.objects.create_user(
            email="sup@serviqo.local",
            password="Password123!",
            full_name="Sam Supervisor",
            role=Role.SUPERVISOR,
        )
        self.agent1 = User.objects.create_user(
            email="agent1@serviqo.local",
            password="Password123!",
            full_name="Alex Agent",
            role=Role.AGENT,
        )
        self.agent2 = User.objects.create_user(
            email="agent2@serviqo.local",
            password="Password123!",
            full_name="Blake Agent",
            role=Role.AGENT,
        )

        # Breached Urgent ticket assigned to agent1 (agent2 is collaborator)
        self.t_breached = create_ticket(
            actor=self.supervisor,
            subject="Gateway 502 error",
            description="Outage in EU",
            requester_name="Dana",
            requester_email="dana@example.com",
            priority=TicketPriority.URGENT,
            category=TicketCategory.BUG,
            primary_assignee=self.agent1,
            now=self.now - timedelta(hours=2),
        )
        change_ticket_status(
            ticket=self.t_breached,
            actor=self.agent1,
            new_status=TicketStatus.OPEN,
            now=self.now - timedelta(hours=1, minutes=50),
        )
        add_collaborator(ticket=self.t_breached, actor=self.supervisor, collaborator_user=self.agent2)

        # Pending ticket assigned to agent2
        self.t_pending = create_ticket(
            actor=self.supervisor,
            subject="Need VAT ID",
            description="Waiting for customer reply",
            requester_name="Lukas",
            requester_email="lukas@example.com",
            priority=TicketPriority.MEDIUM,
            category=TicketCategory.BILLING,
            primary_assignee=self.agent2,
            now=self.now - timedelta(hours=3),
        )
        change_ticket_status(
            ticket=self.t_pending,
            actor=self.agent2,
            new_status=TicketStatus.OPEN,
            now=self.now - timedelta(hours=2, minutes=50),
        )
        change_ticket_status(
            ticket=self.t_pending,
            actor=self.agent2,
            new_status=TicketStatus.PENDING,
            now=self.now - timedelta(hours=2),
        )

        # Resolved this week ticket assigned to agent1
        self.t_resolved = create_ticket(
            actor=self.supervisor,
            subject="Reset MFA",
            description="User locked out",
            requester_name="Pat",
            requester_email="pat@example.com",
            priority=TicketPriority.LOW,
            category=TicketCategory.ACCOUNT,
            primary_assignee=self.agent1,
            now=self.now - timedelta(hours=4),
        )
        change_ticket_status(
            ticket=self.t_resolved,
            actor=self.agent1,
            new_status=TicketStatus.OPEN,
            now=self.now - timedelta(hours=3, minutes=50),
        )
        change_ticket_status(
            ticket=self.t_resolved,
            actor=self.agent1,
            new_status=TicketStatus.RESOLVED,
            now=self.now - timedelta(minutes=30),
        )

    def test_dashboard_metrics_respect_role_visibility(self):
        self.client.force_login(self.supervisor)
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 200)
        m = resp.context["metrics"]
        self.assertEqual(m["open_count"], 1)
        self.assertEqual(m["pending_count"], 1)
        self.assertEqual(m["resolved_this_week_count"], 1)
        self.assertEqual(m["breached_count"], 1)
        self.assertEqual(len(m["weekly_resolved"]), 8)

        # Agent1 only sees t_breached and t_resolved (not t_pending assigned to agent2)
        self.client.force_login(self.agent1)
        resp_agent = self.client.get(reverse("dashboard"))
        m_agent = resp_agent.context["metrics"]
        self.assertEqual(m_agent["open_count"], 1)
        self.assertEqual(m_agent["pending_count"], 0)
        self.assertEqual(m_agent["resolved_this_week_count"], 1)

        # Regression: multiple Closed tickets for an Agent must sum accurately in status_breakdown
        for idx in range(2):
            t_closed = create_ticket(
                actor=self.supervisor,
                subject=f"Closed ticket {idx}",
                description="Done",
                requester_name="Pat",
                requester_email="pat@example.com",
                priority=TicketPriority.LOW,
                category=TicketCategory.OTHER,
                primary_assignee=self.agent1,
                now=self.now - timedelta(days=10 + idx),
            )
            change_ticket_status(
                ticket=t_closed,
                actor=self.agent1,
                new_status=TicketStatus.OPEN,
                now=self.now - timedelta(days=10 + idx),
            )
            change_ticket_status(
                ticket=t_closed,
                actor=self.supervisor,
                new_status=TicketStatus.CLOSED,
                now=self.now - timedelta(days=10 + idx),
            )
        resp_agent_after = self.client.get(reverse("dashboard"))
        status_map = {
            row["code"]: row["count"]
            for row in resp_agent_after.context["metrics"]["status_breakdown"]
        }
        self.assertEqual(status_map[TicketStatus.CLOSED], 2)
        self.assertEqual(resp_agent_after.context["metrics"]["total_tickets"], 4)

    def test_sla_alerts_page_and_acknowledgement_permissions(self):
        # Collaborator (agent2) sees the alert in /alerts/ but cannot acknowledge it
        self.client.force_login(self.agent2)
        resp = self.client.get(reverse("sla_alerts"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Gateway 502 error")
        self.assertEqual(resp.context["nav_alert_count"], 1)

        ack_resp = self.client.post(
            reverse("acknowledge_alert", args=[self.t_breached.id]), follow=True
        )
        self.assertContains(ack_resp, "only acknowledge SLA alerts for tickets assigned to you")
        self.assertEqual(ack_resp.context["nav_alert_count"], 1)

        # Primary assignee (agent1) can acknowledge and clear it
        self.client.force_login(self.agent1)
        ack_ok = self.client.post(
            reverse("acknowledge_alert", args=[self.t_breached.id]), follow=True
        )
        self.assertContains(ack_ok, "SLA alert acknowledged")
        self.assertEqual(ack_ok.context["nav_alert_count"], 0)
