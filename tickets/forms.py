"""Forms for authentication and ticket workflows."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm

from tickets.constants import ReplyKind, TicketCategory, TicketPriority
from tickets.models import User


class EmailAuthenticationForm(AuthenticationForm):
    """Sign-in form using email and password."""

    username = forms.EmailField(
        label="Email address",
        widget=forms.EmailInput(
            attrs={
                "autofocus": True,
                "placeholder": "you@company.com",
                "class": "form-input",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter your password",
                "class": "form-input",
            }
        ),
    )


class TicketForm(forms.Form):
    """Create or edit a support ticket."""

    subject = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-input", "placeholder": "Brief summary of the issue"}),
    )
    description = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-input", "rows": 5, "placeholder": "Full details from the customer"}),
    )
    requester_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-input", "placeholder": "Customer name"}),
    )
    requester_email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-input", "placeholder": "customer@example.com"}),
    )
    priority = forms.ChoiceField(
        choices=TicketPriority.CHOICES,
        initial=TicketPriority.MEDIUM,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    category = forms.ChoiceField(
        choices=TicketCategory.CHOICES,
        initial=TicketCategory.OTHER,
        widget=forms.Select(attrs={"class": "form-input"}),
    )


class TicketCreateForm(TicketForm):
    """Ticket creation form with optional assignee selection for Supervisors."""

    primary_assignee = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True).order_by("full_name", "email"),
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None and not user.is_supervisor:
            self.fields.pop("primary_assignee", None)
        elif user is not None:
            self.fields["primary_assignee"].initial = user


class ReplyForm(forms.Form):
    """Form to add an agent reply, internal note, or customer reply."""

    kind = forms.ChoiceField(
        choices=ReplyKind.CHOICES,
        initial=ReplyKind.AGENT_PUBLIC,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    body = forms.CharField(
        label="Message",
        widget=forms.Textarea(
            attrs={
                "class": "form-input",
                "rows": 4,
                "placeholder": "Write your reply or internal note...",
            }
        ),
    )
