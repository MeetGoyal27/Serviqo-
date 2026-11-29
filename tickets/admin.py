"""Django admin registration for Serviqo models."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from tickets.models import (
    Reply,
    SLAAcknowledgement,
    Ticket,
    TicketCollaborator,
    TicketHistory,
    User,
)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("email", "full_name", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    search_fields = ("email", "full_name")
    ordering = ("email",)

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "role")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "role", "password1", "password2"),
            },
        ),
    )


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "status", "priority", "primary_assignee", "is_archived", "sla_cycle")
    list_filter = ("status", "priority", "category", "is_archived")
    search_fields = ("subject", "description", "requester_email", "requester_name")


@admin.register(TicketCollaborator)
class TicketCollaboratorAdmin(admin.ModelAdmin):
    list_display = ("ticket", "user", "added_by", "added_at")


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "author", "kind", "created_at")
    list_filter = ("kind",)


@admin.register(TicketHistory)
class TicketHistoryAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "actor", "event_type", "old_value", "new_value", "created_at")
    list_filter = ("event_type",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SLAAcknowledgement)
class SLAAcknowledgementAdmin(admin.ModelAdmin):
    list_display = ("ticket", "sla_cycle", "acknowledged_by", "acknowledged_at")
