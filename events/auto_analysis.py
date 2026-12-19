import logging
from datetime import timedelta

from django.db import connections, transaction
from django.db.models import OuterRef, Q, Subquery

from api.models import RuleThreshold
from .fraud_detection import device_candidates, persist_candidates, transfer_candidates
from .models import EventLog, IngestionCounter

logger = logging.getLogger(__name__)


def latest_owners(history, accounts):
    latest = history.filter(account_id=OuterRef("account_id")).order_by("-event_time", "-seq")
    rows = history.filter(account_id__in=accounts, pk=Subquery(latest.values("pk")[:1]))
    return {row.account_id: row for row in rows.only("account_id", "client_id", "event_time")}


def linked_transfers(history, seeds, seconds):
    # A three-transfer chain extends at most two hops either way, including
    # when the middle transfer arrives last. Each query follows one hop.
    found = {row.pk: row for row in seeds}
    frontier = list(found.values())
    gap = timedelta(seconds=seconds)
    for _ in range(2):
        following = {}
        for offset in range(0, len(frontier), 80):
            query = Q()
            for row in frontier[offset:offset + 80]:
                query |= Q(payload__target_account_id=row.account_id,
                           event_time__gte=row.event_time - gap, event_time__lt=row.event_time)
                target = row.payload.get("target_account_id")
                if target:
                    query |= Q(account_id=target, event_time__gt=row.event_time,
                               event_time__lte=row.event_time + gap)
            for row in history.filter(query):
                if row.pk not in found:
                    following[row.pk] = row
        found.update(following)
        frontier = list(following.values())
    return list(found.values())


@transaction.atomic
def analyze_new_events(batch_size=400):
    # A separate mutex serializes consumers without blocking ingestion.
    counter, _ = IngestionCounter.objects.select_for_update().get_or_create(name="auto_processed")
    batch = list(EventLog.objects.filter(auto_analyzed=False).order_by("seq")[:batch_size])
    if not batch:
        return None
    history = EventLog.objects.filter(auto_analyzed=True)
    limits = RuleThreshold.current()
    devices = {row.payload["device_id"] for row in batch if row.payload.get("device_id")}
    previous = list(history.filter(payload__device_id__in=devices))
    candidates = device_candidates(previous + batch, limits)

    # A first login may identify a previously unknown terminal recipient.
    owners = latest_owners(history, {row.account_id for row in batch})
    before = {key: row.client_id for key, row in owners.items()}
    for row in batch:
        old = owners.get(row.account_id)
        if old is None or (row.event_time, row.pk) > (old.event_time, old.pk):
            owners[row.account_id] = row
    changed = {key for key, row in owners.items() if before.get(key) != row.client_id}
    transfers = history.filter(event_type="transfer")
    seeds = [row for row in batch if row.event_type == "transfer"]
    seeds.extend(transfers.filter(payload__target_account_id__in=changed))
    linked = linked_transfers(transfers, seeds, limits["fast_chain_seconds"])
    targets = {row.payload.get("target_account_id") for row in linked}
    owners.update(latest_owners(history, targets - owners.keys() - {None}))
    clients = {key: row.client_id for key, row in owners.items()}
    ids = {row.pk for row in batch}
    candidates.extend(transfer_candidates(linked, clients, limits["fast_chain_seconds"],
                                          new_ids=ids, changed_owners=changed))
    result = persist_candidates(candidates)
    EventLog.objects.filter(pk__in=ids).update(auto_analyzed=True)
    counter.total += len(batch)
    counter.save(update_fields=["total"])
    result["events_analyzed"] = len(batch)
    result["history_events"] = len({row.pk for row in previous + linked} - ids)
    return result


def run_analysis_loop(stop_event):
    from api.services import expire_reviews
    while not stop_event.is_set():
        try:
            expire_reviews()
            while not stop_event.is_set():
                result = analyze_new_events()
                if not result:
                    break
                logger.info("Автоанализ. Новых событий %d, связанных старых %d, новых групп %d",
                            result["events_analyzed"], result["history_events"], result["created"])
        except Exception:
            logger.exception("Ошибка автоанализа. Повтор через 2 минуты")
        finally:
            connections.close_all()
        stop_event.wait(120)
