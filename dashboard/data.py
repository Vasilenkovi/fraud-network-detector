from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import BooleanField, Count, F, Func, OuterRef, Q, Subquery
from django.db.models.functions import TruncDate
from django.utils import timezone

from api.models import FraudAlert, FraudAlertDecision
from events.models import EventLog, RejectedEvent

from .forms import RISK_LEVELS, SCHEMES


def during(queryset, field, start=None, end=None):
    zone = timezone.get_current_timezone()
    if start:
        queryset = queryset.filter(**{
            f"{field}__gte": timezone.make_aware(datetime.combine(start, time.min), zone),
        })
    if end:
        queryset = queryset.filter(**{
            f"{field}__lte": timezone.make_aware(datetime.combine(end, time.max), zone),
        })
    return queryset


def stats(queryset):
    counts = dict(queryset.order_by().values("status").annotate(total=Count("pk")).values_list("status", "total"))
    return [(label, counts.get(code, 0)) for code, label in [
        ("new", "Новые"), ("in_review", "На проверке"), ("confirmed", "Подтверждённые"), ("rejected", "Отклонённые"),
    ]]


def risk_label(score):
    if score is not None:
        for code, (label, lower, upper) in RISK_LEVELS.items():
            if lower <= score < upper or (code == "critical" and score == upper):
                return label, code
    return "Не рассчитан", "unknown"


def risk_condition(field, level):
    if level == "unknown":
        return Q(**{f"{field}__isnull": True}) | Q(**{f"{field}__lt": 0}) | Q(**{f"{field}__gt": 1})
    _, lower, upper = RISK_LEVELS[level]
    end = "lte" if level == "critical" else "lt"
    return Q(**{f"{field}__gte": lower, f"{field}__{end}": upper})


class EventInAlert(Func):
    output_field = BooleanField()
    arity = 2

    def as_postgresql(self, compiler, connection, **extra_context):
        ref, event = self.get_source_expressions()
        ref_sql, ref_params = compiler.compile(ref)
        event_sql, event_params = compiler.compile(event)
        return f"(({ref_sql} -> 'event_ids') @> jsonb_build_array({event_sql}))", (*ref_params, *event_params)

    def as_sqlite(self, compiler, connection, **extra_context):
        ref, event = self.get_source_expressions()
        ref_sql, ref_params = compiler.compile(ref)
        event_sql, event_params = compiler.compile(event)
        return (
            f"EXISTS (SELECT 1 FROM json_each({ref_sql}, '$.event_ids') WHERE value = {event_sql})",
            (*ref_params, *event_params),
        )


def alerts_by_event(expression):
    return FraudAlert.objects.filter(EventInAlert(F("graph_ref"), expression)).order_by(
        F("risk_score").desc(nulls_last=True), "-created_at", "-pk",
    )


def transfer_events():
    return EventLog.objects.filter(event_type=EventLog.EventTypes.TRANSACTION).order_by("-event_time", "-seq")


def with_linked_alert(queryset):
    linked = alerts_by_event(OuterRef("event_id"))
    return queryset.annotate(
        alert_id=Subquery(linked.values("alert_id")[:1]),
        alert_status=Subquery(linked.values("status")[:1]),
        alert_risk=Subquery(linked.values("risk_score")[:1]),
    )


def registry(filters):
    queryset = transfer_events()
    data = filters.cleaned_data
    queryset = during(queryset, "event_time", data["start"], data["end"])
    if data["q"]:
        name = data["q"]
        queryset = queryset.filter(
            Q(event_id__icontains=name) | Q(client_id__icontains=name)
            | Q(account_id__icontains=name) | Q(payload__target_account_id__icontains=name),
        )
    for field, lookup in (("amount_min", "gte"), ("amount_max", "lte")):
        if data[field] is not None:
            queryset = queryset.filter(**{f"payload__amount__{lookup}": float(data[field])})
    if data["amount_min"] is not None or data["amount_max"] is not None:
        queryset = queryset.filter(payload__amount__isnull=False).exclude(payload__amount=None)
    queryset = with_linked_alert(queryset)
    if data["status"] == "unlinked":
        queryset = queryset.filter(alert_id__isnull=True)
    elif data["status"]:
        queryset = queryset.filter(alert_status=data["status"])
    if data["risk"]:
        queryset = queryset.filter(risk_condition("alert_risk", data["risk"]))
    return queryset


def operation_row(event):
    payload = event.payload if isinstance(event.payload, dict) else {}
    try:
        amount = Decimal(str(payload.get("amount")))
        if not amount.is_finite():
            amount = None
    except InvalidOperation:
        amount = None
    status = getattr(event, "alert_status", None)
    risk, risk_class = risk_label(getattr(event, "alert_risk", None))
    return {
        "seq": event.seq,
        "id": event.event_id,
        "date": event.event_time,
        "client": event.client_id,
        "sender": event.account_id,
        "recipient": payload.get("target_account_id"),
        "amount": amount,
        "currency": payload.get("currency"),
        "channel": payload.get("channel"),
        "source": event.source,
        "operation": event.get_event_type_display(),
        "alert_id": getattr(event, "alert_id", None),
        "status_code": status,
        "status": dict(FraudAlert.Status.choices).get(status),
        "risk": risk,
        "risk_class": risk_class,
    }


def daily(queryset, field, *group_fields):
    return queryset.order_by().annotate(day=TruncDate(field)).values("day", *group_fields).annotate(total=Count("pk"))


def analytics_data(start, end):
    cases = during(FraudAlert.objects.all(), "created_at", start, end)
    decisions = during(FraudAlertDecision.objects.all(), "created_at", start, end)
    transfers = during(transfer_events(), "event_time", start, end)
    transfer_days = {row["day"]: row["total"] for row in daily(transfers, "event_time")}
    decision_days = {
        (row["day"], row["status"]): row["total"] for row in daily(decisions, "created_at", "status")
    }
    open_cases = cases.filter(status__in=(FraudAlert.Status.NEW, FraudAlert.Status.IN_REVIEW))
    open_days = {row["day"]: row["total"] for row in daily(open_cases, "created_at")}
    days = [start + timedelta(days=index) for index in range((end - start).days + 1)]
    distribution = Counter()
    for row in cases.order_by().values("risk_score").annotate(total=Count("pk")):
        label, code = risk_label(row["risk_score"])
        distribution[(label, code)] += row["total"]
    schemes = cases.order_by().values("scheme").annotate(total=Count("pk")).order_by("-total", "scheme")
    return {
        "stats": stats(cases),
        "metrics": [
            ("События в журнале", during(EventLog.objects.all(), "received_at", start, end).count()),
            ("Отклонено при приёме", during(RejectedEvent.objects.all(), "received_at", start, end).count()),
            ("Отброшено дублей", None),
        ],
        "risk_counts": [
            (label, code, distribution[(label, code)])
            for label, code in [(value[0], key) for key, value in RISK_LEVELS.items()] + [("Не рассчитан", "unknown")]
        ],
        "schemes": [(SCHEMES.get(row["scheme"], row["scheme"]), row["total"]) for row in schemes],
        "series": {
            "days": [day.isoformat() for day in days],
            "flow": [transfer_days.get(day, 0) for day in days],
            "confirmed": [decision_days.get((day, FraudAlert.Status.CONFIRMED), 0) for day in days],
            "rejected": [decision_days.get((day, FraudAlert.Status.REJECTED), 0) for day in days],
            "open": [open_days.get(day, 0) for day in days],
        },
    }
