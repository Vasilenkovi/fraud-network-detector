from .rejected_events import RejectedEventsView
from django.urls import path
from .stats import StatsView

from .alert_transactions import AlertTransactionsView
from .graph_views import InvestigationGraphView
from .inject import InjectView
from .views import (
    AlertDecisionView,
    AlertDetailView,
    AlertListView,
    ReplayCreateView,
    ReplayDetailView,
    ReplayStatusView,
)
from .thresholds import ThresholdsView

urlpatterns = [
    path("admin/rejected-events/", RejectedEventsView.as_view(), name="admin-rejected-events"),
    path("graph/", InvestigationGraphView.as_view(), name="investigation-graph"),
    path("stats/", StatsView.as_view(), name="stats"),
    path("alerts/", AlertListView.as_view(), name="alert-list"),
    path("alerts/<str:alert_id>/transactions/", AlertTransactionsView.as_view(), name="alert-transactions"),
    path("alerts/<str:alert_id>/", AlertDetailView.as_view(), name="alert-detail"),
    path("generator/inject/", InjectView.as_view(), name="generator-inject"),
    path("alerts/<str:alert_id>/decision/", AlertDecisionView.as_view(), name="alert-decision"),
    path("admin/thresholds/", ThresholdsView.as_view(), name="admin-thresholds"),
    path("replay/", ReplayCreateView.as_view(), name="replay-create"),
    path("replay/<uuid:task_id>/status/", ReplayStatusView.as_view(), name="replay-status"),
    path("replay/<uuid:task_id>/", ReplayDetailView.as_view(), name="replay-detail"),
]
