"""URL routes for the tickets app."""

from django.urls import path

from tickets import views

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("alerts/", views.sla_alerts_view, name="sla_alerts"),
    path("alerts/<int:pk>/acknowledge/", views.acknowledge_alert_view, name="acknowledge_alert"),
    path("tickets/", views.ticket_queue_view, name="ticket_queue"),
    path("tickets/export/", views.ticket_export_csv_view, name="ticket_export_csv"),
    path("tickets/bulk/", views.ticket_bulk_action_view, name="ticket_bulk_action"),
    path("tickets/new/", views.ticket_create_view, name="ticket_create"),
    path("tickets/<int:pk>/", views.ticket_detail_view, name="ticket_detail"),
    path("tickets/<int:pk>/edit/", views.ticket_edit_view, name="ticket_edit"),
]
