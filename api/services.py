from datetime import timedelta

from django.db import transaction
from rest_framework.exceptions import APIException
from django.utils import timezone

from events.neo4j_client import Neo4jGraphClient
from .models import FraudAlert, FraudAlertDecision, ReviewTab


class ReviewConflict(APIException):
    status_code = 409


def check_access(alert, analyst):
    if alert.status not in (FraudAlert.Status.NEW, FraudAlert.Status.IN_REVIEW):
        raise ReviewConflict("Решение уже принято.")
    if alert.review_tabs.filter(expires__gt=timezone.now()).exclude(analyst=analyst).exists():
        raise ReviewConflict("Карточка закреплена за другим аналитиком.")


@transaction.atomic
def review_tab(alert_id, analyst, token, release=False):
    alert = FraudAlert.objects.select_for_update().get(alert_id=alert_id)
    tabs = alert.review_tabs
    tabs.filter(expires__lte=timezone.now()).delete()
    if release:
        tabs.filter(analyst=analyst, token=token).delete()
        if alert.status == FraudAlert.Status.IN_REVIEW and not tabs.exists():
            alert.status = FraudAlert.Status.NEW
    else:
        check_access(alert, analyst)
        tabs.update_or_create(analyst=analyst, token=token,
                              defaults={"expires": timezone.now() + timedelta(seconds=120)})
        alert.status = FraudAlert.Status.IN_REVIEW
    alert.save(update_fields=["status"])
    return alert.get_status_display()


@transaction.atomic
def expire_reviews():
    now = timezone.now()
    stale = ReviewTab.objects.filter(expires__lte=now).values("alert_id")
    alerts = FraudAlert.objects.select_for_update().filter(pk__in=stale).order_by("pk")
    for alert in alerts:
        alert.review_tabs.filter(expires__lte=now).delete()
        if alert.status == FraudAlert.Status.IN_REVIEW and not alert.review_tabs.exists():
            FraudAlert.objects.filter(pk=alert.pk).update(status=FraudAlert.Status.NEW)


def get_alert_graph(alert: FraudAlert) -> dict:
    """Fetch only the graph fragment referenced by this alert from Neo4j."""
    ref = alert.graph_ref or {}
    client = Neo4jGraphClient(initialize_constraints=False)
    try:
        return client.get_subgraph(
            client_ids=ref.get("client_ids", []),
            account_ids=ref.get("account_ids", []),
            device_ids=ref.get("device_ids", []),
            event_ids=ref.get("event_ids", []),
        )
    finally:
        client.close()


@transaction.atomic
def record_decision(*, alert: FraudAlert, analyst, status: str, comment: str) -> FraudAlertDecision:
    alert = FraudAlert.objects.select_for_update().get(pk=alert.pk)
    check_access(alert, analyst)
    alert.review_tabs.all().delete()
    decision = FraudAlertDecision.objects.create(
        alert=alert, analyst=analyst, status=status, comment=comment
    )
    alert.status = status
    alert.save(update_fields=["status", "updated_at"])
    return decision
