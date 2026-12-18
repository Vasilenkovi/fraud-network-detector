from django.db.models import Count
from rest_framework.response import Response
from rest_framework.views import APIView

from events.models import EventLog, IngestionCounter, RejectedEvent
from .models import FraudAlert


class StatsView(APIView):
    def get(self, request):
        counts = dict(FraudAlert.objects.order_by().values("status").annotate(
            count=Count("pk"),
        ).values_list("status", "count"))
        duplicates = IngestionCounter.objects.filter(pk="duplicates").values_list("total", flat=True).first()
        return Response({
            "alerts": {key: counts.get(key, 0) for key in FraudAlert.Status.values},
            "events": {
                "received": EventLog.objects.count(),
                "rejected": RejectedEvent.objects.count(),
                "duplicates": duplicates or 0,
            },
        })
