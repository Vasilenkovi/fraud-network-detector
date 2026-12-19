import csv
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from api.graph import DEFAULT_BRANCHES, EDGE_TYPES, MAX_BRANCHES, NODE_TYPES
from api.models import FraudAlert
from api.services import record_decision, review_tab, ReviewConflict

from .data import analytics_data, operation_row, registry, risk_label, stats, transfer_events, with_linked_alert
from .forms import AnalyticsFilters, DecisionForm, InvestigationFilters, SCHEMES, TransactionFilters

PAGE_SIZE = 20
EXPORT_LIMIT = 5000


def _alert_row(alert):
    risk, risk_class = risk_label(alert.risk_score)
    return {
        "alert": alert,
        "scheme": SCHEMES.get(alert.scheme, alert.scheme),
        "risk": risk,
        "risk_percent": alert.risk_score * 100 if risk_class != "unknown" else None,
        "risk_class": risk_class,
        "participants": len(alert.participants or []),
    }


def _page(request, queryset, transform):
    page = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return {
        "page": page,
        "page_numbers": page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
        "page_rows": [transform(row) for row in page],
        "page_query": query.urlencode(),
    }


@login_required
@never_cache
@require_GET
def home(request):
    cases = FraudAlert.objects.all().order_by("-created_at", "-pk")
    return render(request, "dashboard/home.html", {
        "stats": stats(cases),
        "recent": [_alert_row(alert) for alert in cases[:6]],
    })


@login_required
@never_cache
@require_GET
def investigations(request):
    form = InvestigationFilters(request.GET)
    cases = FraudAlert.objects.all().order_by("-created_at", "-pk")
    queue_stats = stats(cases)
    if form.is_valid():
        values = form.cleaned_data
        if values["q"]:
            name = values["q"]
            cases = cases.filter(Q(alert_id__icontains=name) | Q(reason__icontains=name)
                                 | Q(participants__icontains=name))
        for field in ("status", "scheme"):
            if values[field]:
                cases = cases.filter(**{field: values[field]})
        if values["risk_min"] is not None:
            cases = cases.filter(risk_score__gte=values["risk_min"] / 100, risk_score__lte=1)
        if values["sort"] == "risk":
            cases = cases.order_by(F("risk_score").desc(nulls_last=True), "-created_at", "-pk")
    else:
        cases = cases.none()

    return render(request, "dashboard/investigations.html", {
        "form": form, "stats": queue_stats, **_page(request, cases, _alert_row),
    }, status=200 if form.is_valid() else 400)


def _investigation(request, alert, form, *, status=200):
    from events.scoring_v1 import ROLE_LABELS

    participants = [
        {**person, "label": ROLE_LABELS.get(person.get("role"), person.get("role") or "Участник")}
        for person in alert.participants or []
    ]
    return render(request, "dashboard/investigation.html", {
        **_alert_row(alert),
        "form": form,
        "can_decide": alert.status in (FraudAlert.Status.NEW, FraudAlert.Status.IN_REVIEW),
        "nodes": NODE_TYPES.items(),
        "edges": EDGE_TYPES.items(),
        "max_branches": MAX_BRANCHES,
        "default_branches": DEFAULT_BRANCHES,
        "decisions": alert.decisions.select_related("analyst")[:20],
        "people": participants,
    }, status=status)


@login_required
@never_cache
@require_GET
def investigation(request, alert_id):
    return _investigation(
        request, get_object_or_404(FraudAlert, alert_id=alert_id), DecisionForm(),
    )


@login_required
@never_cache
@require_POST
def review(request, alert_id):
    try:
        token = UUID(request.POST.get("token", ""))
        label = review_tab(alert_id, request.user, token, request.POST.get("action") == "release")
    except ValueError:
        return JsonResponse({"detail": "Некорректный идентификатор вкладки."}, status=400)
    except FraudAlert.DoesNotExist:
        raise Http404
    except ReviewConflict as exc:
        return JsonResponse({"detail": str(exc.detail)}, status=409)
    return JsonResponse({"label": label})


@login_required
@never_cache
@require_POST
def decision(request, alert_id):
    alert = get_object_or_404(FraudAlert, alert_id=alert_id)
    form = DecisionForm(request.POST)
    if not form.is_valid():
        return _investigation(request, alert, form, status=400)
    try:
        record_decision(alert=alert, analyst=request.user, **form.cleaned_data)
    except ReviewConflict as exc:
        alert.refresh_from_db()
        messages.error(request, str(exc.detail))
        return _investigation(request, alert, form, status=409)
    messages.success(request, "Решение сохранено.")
    return redirect("dashboard:investigation", alert_id=alert.alert_id)


@login_required
@never_cache
@require_GET
def analytics(request):
    form = AnalyticsFilters(request.GET)
    data = {}
    if form.is_valid():
        data = analytics_data(**form.cleaned_data)
        if not request.GET:
            form = AnalyticsFilters({key: value.isoformat() for key, value in form.cleaned_data.items()})
    return render(request, "dashboard/analytics.html", {"form": form, **data})


@login_required
@never_cache
@require_GET
def transactions(request):
    form = TransactionFilters(request.GET)
    queryset = registry(form) if form.is_valid() else transfer_events().none()
    query = request.GET.copy()
    query.pop("page", None)
    context = _page(request, queryset, operation_row)
    counts = {}
    if context["page"].paginator.count:
        counts = dict(queryset.order_by().values("alert_status").annotate(
            total=Count("pk"),
        ).values_list("alert_status", "total"))
    context["stats"] = [
        ("Всего транзакций", context["page"].paginator.count),
        ("Без расследования", counts.get(None, 0)),
        ("На проверке", counts.get(FraudAlert.Status.IN_REVIEW, 0)),
        ("В подтверждённых группах", counts.get(FraudAlert.Status.CONFIRMED, 0)),
    ]
    return render(request, "dashboard/transactions.html", {
        "form": form, "export_query": query.urlencode(), **context,
    })


@login_required
@never_cache
@require_GET
def transaction_detail(request, seq):
    event = get_object_or_404(with_linked_alert(transfer_events()), seq=seq)
    return render(request, "dashboard/transaction.html", {"operation": operation_row(event)})


def _csv_text(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\r", "\t", "\n")):
        return "'" + text
    return text


@login_required
@never_cache
@require_GET
def transaction_export(request):
    form = TransactionFilters(request.GET)
    if not form.is_valid():
        return HttpResponse("Исправьте параметры фильтра.", status=400)
    events = list(registry(form)[:EXPORT_LIMIT + 1])
    if len(events) > EXPORT_LIMIT:
        return HttpResponse("Сузьте фильтр до 5000 переводов для выгрузки.", status=400)
    response = HttpResponse("\ufeff", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="fraud-graph-transactions.csv"'
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["ID события", "Дата", "Счёт отправителя", "Счёт получателя", "Сумма",
                     "Валюта", "Тип", "Канал", "Расследование", "Статус расследования", "Риск расследования"])
    for event in events:
        row = operation_row(event)
        writer.writerow([
            _csv_text(row["id"]), timezone.localtime(row["date"]).isoformat(),
            _csv_text(row["sender"]), _csv_text(row["recipient"]), row["amount"],
            _csv_text(row["currency"]), row["operation"], _csv_text(row["channel"]),
            _csv_text(row["alert_id"]), row["status"], row["risk"],
        ])
    return response
