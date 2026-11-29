"""Views for authentication, ticket queue, detail workflows, bulk actions, and CSV export."""

import csv
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from tickets.constants import (
    ALLOWED_STATUS_TRANSITIONS,
    DEFAULT_PAGE_SIZE,
    SUPERVISOR_ONLY_TARGET_STATUSES,
    TicketCategory,
    TicketPriority,
    TicketStatus,
)
from tickets.forms import EmailAuthenticationForm, ReplyForm, TicketCreateForm, TicketForm
from tickets.models import SLAAcknowledgement, Ticket, User
from tickets.services import (
    BusinessRuleError,
    acknowledge_sla_alert,
    add_collaborator,
    add_reply,
    archive_ticket,
    can_acknowledge_alert,
    can_archive_or_restore,
    can_edit_ticket,
    can_manage_collaborators,
    can_reassign_ticket,
    can_view_ticket,
    change_ticket_status,
    compute_sla_state,
    create_ticket,
    filter_and_sort_tickets,
    get_dashboard_metrics,
    get_sla_alert_rows,
    reassign_ticket,
    remove_collaborator,
    restore_ticket,
    sanitize_csv_cell,
    update_ticket,
    visible_tickets_qs,
)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = EmailAuthenticationForm(request, data=request.POST)
        if form.is_valid():
            login(request, form.get_user())
            next_url = request.POST.get("next") or request.GET.get("next") or "dashboard"
            return redirect(next_url)
    else:
        form = EmailAuthenticationForm(request)

    return render(
        request,
        "tickets/login.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


@require_POST
@login_required
def logout_view(request):
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("login")


@login_required
def dashboard_view(request):
    """Landing dashboard with real persisted KPIs, breakdowns, and 8-week chart."""
    metrics = get_dashboard_metrics(request.user)
    return render(request, "tickets/dashboard.html", {"metrics": metrics})


@login_required
def sla_alerts_view(request):
    """List active tickets that are breached or in their warning window."""
    alert_rows = get_sla_alert_rows(request.user)
    for row in alert_rows:
        row["can_ack"] = can_acknowledge_alert(request.user, row["ticket"])
    return render(request, "tickets/alerts.html", {"alert_rows": alert_rows})


@require_POST
@login_required
def acknowledge_alert_view(request, pk):
    ticket = get_object_or_404(Ticket, pk=pk)
    if not can_view_ticket(request.user, ticket):
        return render(request, "403.html", status=403)
    try:
        acknowledge_sla_alert(ticket=ticket, actor=request.user)
        messages.success(request, f"SLA alert acknowledged for Ticket #{ticket.id}.")
    except (BusinessRuleError, PermissionDenied) as exc:
        messages.error(request, str(exc))
    return redirect("sla_alerts")


@login_required
def ticket_queue_view(request):
    qs, filters = filter_and_sort_tickets(request.user, request.GET)
    paginator = Paginator(qs, DEFAULT_PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))

    page_tickets = list(page_obj.object_list)
    ack_pairs = set()
    if page_tickets:
        ack_pairs = set(
            SLAAcknowledgement.objects.filter(
                ticket_id__in=[t.id for t in page_tickets]
            ).values_list("ticket_id", "sla_cycle")
        )

    ticket_rows = [
        {
            "ticket": t,
            "sla": compute_sla_state(t, acknowledged_cycles=ack_pairs),
        }
        for t in page_tickets
    ]

    # Preserve active filters/sort across pagination links and export URL.
    preserved = {k: v for k, v in filters.items() if v}
    filter_query_string = urlencode(preserved)

    staff_users = User.objects.filter(is_active=True).order_by("full_name", "email")
    bulk_results = request.session.pop("bulk_results", None)

    return render(
        request,
        "tickets/queue.html",
        {
            "page_obj": page_obj,
            "ticket_rows": ticket_rows,
            "total_matches": paginator.count,
            "filters": filters,
            "filter_query_string": filter_query_string,
            "status_choices": TicketStatus.CHOICES,
            "priority_choices": TicketPriority.CHOICES,
            "category_choices": TicketCategory.CHOICES,
            "staff_users": staff_users,
            "bulk_results": bulk_results,
        },
    )


@login_required
def ticket_export_csv_view(request):
    qs, _ = filter_and_sort_tickets(request.user, request.GET)
    tickets = list(qs)
    ack_pairs = set()
    if tickets:
        ack_pairs = set(
            SLAAcknowledgement.objects.filter(
                ticket_id__in=[t.id for t in tickets]
            ).values_list("ticket_id", "sla_cycle")
        )

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="serviqo-tickets.csv"'

    writer = csv.writer(response)
    writer.writerow(
        [
            "ID",
            "Subject",
            "Status",
            "Priority",
            "Category",
            "Requester Name",
            "Requester Email",
            "Primary Assignee",
            "Collaborators",
            "SLA Status",
            "Archived",
            "Created At (UTC)",
            "Updated At (UTC)",
        ]
    )
    for t in tickets:
        sla = compute_sla_state(t, acknowledged_cycles=ack_pairs)
        collab_names = ", ".join(c.full_name for c in t.collaborators.all())
        writer.writerow(
            [
                t.id,
                sanitize_csv_cell(t.subject),
                sanitize_csv_cell(t.get_status_display()),
                sanitize_csv_cell(t.get_priority_display()),
                sanitize_csv_cell(t.get_category_display()),
                sanitize_csv_cell(t.requester_name),
                sanitize_csv_cell(t.requester_email),
                sanitize_csv_cell(t.primary_assignee.full_name),
                sanitize_csv_cell(collab_names),
                sanitize_csv_cell(sla.status),
                "Yes" if t.is_archived else "No",
                t.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                t.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
            ]
        )
    return response


@require_POST
@login_required
def ticket_bulk_action_view(request):
    raw_ids = request.POST.getlist("ticket_ids")
    action = request.POST.get("action", "").strip()
    target_assignee_id = request.POST.get("target_assignee", "").strip()
    next_url = request.POST.get("next") or "/tickets/"

    if not raw_ids:
        messages.warning(request, "Select at least one ticket to run a bulk action.")
        return redirect(next_url)

    target_assignee = None
    if action == "reassign":
        if not target_assignee_id.isdigit():
            messages.error(request, "Choose a valid assignee for bulk reassignment.")
            return redirect(next_url)
        target_assignee = get_object_or_404(User, pk=int(target_assignee_id), is_active=True)
    elif action != "close":
        messages.error(request, "Unsupported bulk action.")
        return redirect(next_url)

    ticket_ids = [int(tid) for tid in raw_ids if tid.isdigit()]
    tickets_by_id = {
        t.id: t
        for t in Ticket.objects.filter(id__in=ticket_ids).select_related("primary_assignee")
    }

    results = []
    for tid in ticket_ids:
        ticket = tickets_by_id.get(tid)
        if ticket is None or not can_view_ticket(request.user, ticket):
            results.append(
                {"id": tid, "ok": False, "message": "Ticket not found or access denied."}
            )
            continue

        try:
            if action == "reassign":
                reassign_ticket(ticket=ticket, actor=request.user, new_assignee=target_assignee)
                results.append(
                    {
                        "id": tid,
                        "ok": True,
                        "message": f"Reassigned to {target_assignee.full_name}.",
                    }
                )
            elif action == "close":
                change_ticket_status(
                    ticket=ticket, actor=request.user, new_status=TicketStatus.CLOSED
                )
                results.append({"id": tid, "ok": True, "message": "Closed."})
        except (BusinessRuleError, PermissionDenied) as exc:
            results.append({"id": tid, "ok": False, "message": f"Refused: {exc}"})

    request.session["bulk_results"] = results
    return redirect(next_url)


@login_required
def ticket_create_view(request):
    form = TicketCreateForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        assignee = form.cleaned_data.get("primary_assignee") or request.user
        try:
            ticket = create_ticket(
                actor=request.user,
                subject=form.cleaned_data["subject"],
                description=form.cleaned_data["description"],
                requester_name=form.cleaned_data["requester_name"],
                requester_email=form.cleaned_data["requester_email"],
                priority=form.cleaned_data["priority"],
                category=form.cleaned_data["category"],
                primary_assignee=assignee,
            )
            messages.success(request, f"Ticket #{ticket.id} created.")
            return redirect("ticket_detail", pk=ticket.id)
        except (BusinessRuleError, PermissionDenied) as exc:
            messages.error(request, str(exc))

    return render(request, "tickets/ticket_form.html", {"form": form, "is_edit": False})


@login_required
def ticket_edit_view(request, pk):
    ticket = get_object_or_404(Ticket.objects.select_related("primary_assignee"), pk=pk)
    if not can_edit_ticket(request.user, ticket):
        return render(request, "403.html", status=403)

    initial = {
        "subject": ticket.subject,
        "description": ticket.description,
        "requester_name": ticket.requester_name,
        "requester_email": ticket.requester_email,
        "priority": ticket.priority,
        "category": ticket.category,
    }
    form = TicketForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            update_ticket(
                ticket=ticket,
                actor=request.user,
                subject=form.cleaned_data["subject"],
                description=form.cleaned_data["description"],
                requester_name=form.cleaned_data["requester_name"],
                requester_email=form.cleaned_data["requester_email"],
                priority=form.cleaned_data["priority"],
                category=form.cleaned_data["category"],
            )
            messages.success(request, f"Ticket #{ticket.id} updated.")
            return redirect("ticket_detail", pk=ticket.id)
        except (BusinessRuleError, PermissionDenied) as exc:
            messages.error(request, str(exc))

    return render(
        request,
        "tickets/ticket_form.html",
        {"form": form, "ticket": ticket, "is_edit": True},
    )


def _handle_ticket_detail_post(request, ticket):
    action = request.POST.get("action", "").strip()
    try:
        if action == "status":
            new_status = request.POST.get("new_status", "").strip()
            change_ticket_status(ticket=ticket, actor=request.user, new_status=new_status)
            messages.success(request, f"Status updated to {ticket.get_status_display()}.")

        elif action == "reply":
            reply_form = ReplyForm(request.POST)
            if reply_form.is_valid():
                add_reply(
                    ticket=ticket,
                    actor=request.user,
                    kind=reply_form.cleaned_data["kind"],
                    body=reply_form.cleaned_data["body"],
                )
                messages.success(request, "Reply added.")
            else:
                messages.error(request, "Please enter a valid reply message.")

        elif action == "reassign":
            assignee_id = request.POST.get("new_assignee", "").strip()
            if not assignee_id.isdigit():
                raise BusinessRuleError("Please choose a valid user to assign.")
            new_assignee = get_object_or_404(User, pk=int(assignee_id), is_active=True)
            reassign_ticket(ticket=ticket, actor=request.user, new_assignee=new_assignee)
            messages.success(request, f"Reassigned to {new_assignee.full_name}.")

        elif action == "add_collaborator":
            user_id = request.POST.get("collaborator_id", "").strip()
            if not user_id.isdigit():
                raise BusinessRuleError("Please choose a valid user.")
            collab_user = get_object_or_404(User, pk=int(user_id), is_active=True)
            add_collaborator(ticket=ticket, actor=request.user, collaborator_user=collab_user)
            messages.success(request, f"Added {collab_user.full_name} as a collaborator.")

        elif action == "remove_collaborator":
            user_id = request.POST.get("collaborator_id", "").strip()
            if not user_id.isdigit():
                raise BusinessRuleError("Invalid collaborator.")
            collab_user = get_object_or_404(User, pk=int(user_id))
            remove_collaborator(ticket=ticket, actor=request.user, collaborator_user=collab_user)
            messages.success(request, f"Removed {collab_user.full_name} from collaborators.")

        elif action == "archive":
            archive_ticket(ticket=ticket, actor=request.user)
            messages.success(request, f"Ticket #{ticket.id} archived.")

        elif action == "restore":
            restore_ticket(ticket=ticket, actor=request.user)
            messages.success(request, f"Ticket #{ticket.id} restored.")

        elif action == "acknowledge_alert":
            acknowledge_sla_alert(ticket=ticket, actor=request.user)
            messages.success(request, "SLA alert acknowledged for the current cycle.")

        else:
            messages.error(request, "Unknown action.")
    except (BusinessRuleError, PermissionDenied) as exc:
        messages.error(request, str(exc))


@login_required
def ticket_detail_view(request, pk):
    ticket = get_object_or_404(
        Ticket.objects.select_related("primary_assignee", "created_by", "archived_by").prefetch_related(
            "collaborators"
        ),
        pk=pk,
    )
    if not can_view_ticket(request.user, ticket):
        return render(request, "403.html", status=403)

    if request.method == "POST":
        _handle_ticket_detail_post(request, ticket)
        return redirect("ticket_detail", pk=ticket.id)

    sla = compute_sla_state(ticket)
    allowed_next = []
    if not ticket.is_archived:
        for code in ALLOWED_STATUS_TRANSITIONS.get(ticket.status, set()):
            if code in SUPERVISOR_ONLY_TARGET_STATUSES and not request.user.is_supervisor:
                continue
            allowed_next.append((code, dict(TicketStatus.CHOICES)[code]))
        # Deterministic display order matching lifecycle
        order_index = {code: idx for idx, (code, _) in enumerate(TicketStatus.CHOICES)}
        allowed_next.sort(key=lambda item: order_index.get(item[0], 99))

    collaborators = list(ticket.collaborators.all().order_by("full_name"))
    excluded_ids = {ticket.primary_assignee_id} | {c.id for c in collaborators}
    available_collaborators = User.objects.filter(is_active=True).exclude(id__in=excluded_ids).order_by("full_name")
    staff_users = User.objects.filter(is_active=True).order_by("full_name", "email")

    replies = ticket.replies.select_related("author").all()
    history_entries = ticket.history_entries.select_related("actor").all()

    return render(
        request,
        "tickets/ticket_detail.html",
        {
            "ticket": ticket,
            "sla": sla,
            "allowed_next": allowed_next,
            "collaborators": collaborators,
            "available_collaborators": available_collaborators,
            "staff_users": staff_users,
            "replies": replies,
            "history_entries": history_entries,
            "reply_form": ReplyForm(),
            "can_edit": can_edit_ticket(request.user, ticket),
            "can_reassign": can_reassign_ticket(request.user, ticket),
            "can_manage_collabs": can_manage_collaborators(request.user, ticket),
            "can_archive": can_archive_or_restore(request.user),
            "can_ack_alert": can_acknowledge_alert(request.user, ticket),
        },
    )
