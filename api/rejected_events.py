from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from events.models import RejectedEvent


class RejectedEventsView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        records = RejectedEvent.objects.order_by("-received_at", "-pk")
        return Response([
            {"raw": row.raw, "reason": row.reason, "timestamp": row.received_at}
            for row in records.iterator()
        ])
