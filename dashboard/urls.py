from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("investigations/", views.investigations, name="investigations"),
    path("investigations/<str:alert_id>/", views.investigation, name="investigation"),
    path("investigations/<str:alert_id>/decision/", views.decision, name="decision"),
    path("investigations/<str:alert_id>/review/", views.review, name="review"),
    path("analytics/", views.analytics, name="analytics"),
    path("transactions/", views.transactions, name="transactions"),
    path("transactions/export/", views.transaction_export, name="transaction_export"),
    path("transactions/<int:seq>/", views.transaction_detail, name="transaction_detail"),
]
