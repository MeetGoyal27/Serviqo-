"""Views for authentication and core Serviqo pages."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from tickets.forms import EmailAuthenticationForm
from tickets.services import visible_tickets_qs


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
    """Initial authenticated landing page (full metrics added in Stage 5)."""
    ticket_count = visible_tickets_qs(request.user).count()
    return render(
        request,
        "tickets/dashboard.html",
        {"ticket_count": ticket_count},
    )
