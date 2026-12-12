import logging

from django.http import JsonResponse
from neo4j.exceptions import DriverError, Neo4jError
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from events.graph_reader import read_graph

from .graph import GraphOptions, graph_response
from .models import FraudAlert

logger = logging.getLogger(__name__)


class InvestigationGraphView(APIView):
    permission_classes = [IsAuthenticated]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def get(self, request):
        form = GraphOptions(request.query_params)
        if not form.is_valid():
            return JsonResponse({"errors": {
                key: list(errors) for key, errors in form.errors.items()
            }}, status=400)

        options = form.cleaned_data
        alert = None
        if options["alert_id"]:
            alert = FraudAlert.objects.filter(alert_id=options["alert_id"]).first()
            if alert is None:
                return JsonResponse({"detail": "Расследование не найдено."}, status=404)

        try:
            snapshot = read_graph(
                alert=alert, client_id=options["client_id"] or None, depth=options["depth"] or 2,
                start_time=options["start_time"], end_time=options["end_time"],
            )
        except (DriverError, Neo4jError):
            logger.warning("Cannot obtain investigation graph from Neo4j", exc_info=True)
            return JsonResponse({"detail": "Не удалось получить граф из Neo4j."}, status=503)

        return JsonResponse(graph_response(snapshot, alert.scheme if alert else None, options))
