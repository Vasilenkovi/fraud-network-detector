from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from dashboard.data import operation_row, transfer_events
from .models import FraudAlert


class AlertTransactionsView(APIView):
    def get(self, request, alert_id):
        alert = get_object_or_404(FraudAlert, alert_id=alert_id)
        ref = alert.graph_ref
        ids = ref.get("event_ids") if isinstance(ref, dict) else None
        if not isinstance(ids, list) or not all(isinstance(key, str) and key.strip() for key in ids):
            return Response([])
        events = transfer_events().filter(
            event_id__in=ids,
        ).order_by("event_time", "seq")
        rows = []
        previous = None
        for event in events.iterator():
            row = operation_row(event)
            rows.append({
                "event_id": event.event_id,
                "source_account": event.account_id,
                "target_account": row["recipient"],
                "amount": row["amount"],
                "timestamp": event.event_time,
                "time_diff_seconds": int((event.event_time - previous).total_seconds()) if previous else 0,
            })
            previous = event.event_time
        return Response(rows)
