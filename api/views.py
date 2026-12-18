from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.utils import timezone

from dashboard.forms import SCHEMES
from .models import FraudAlert, ReplayRun
from .serializers import (
    AlertDecisionSerializer,
    AlertFullSerializer,
    AlertShortSerializer,
    ReplayCreateSerializer,
    ReplayRunSerializer,
)
from .services import record_decision


class AlertListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = FraudAlert.objects.all()
        allowed = {"status", "scheme", "min_risk", "limit", "offset"}
        if any(key not in allowed or len(values) != 1 or not values[0].strip()
               for key, values in request.query_params.lists()):
            return Response({"detail": "Проверьте параметры списка."}, status=400)
        alert_status = request.query_params.get("status")
        if alert_status:
            if alert_status not in FraudAlert.Status.values:
                return Response({"detail": "Недопустимый status."}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(status=alert_status)
        scheme = request.query_params.get("scheme")
        if scheme and scheme not in SCHEMES:
            return Response({"detail": "Неизвестный тип схемы."}, status=400)
        if scheme:
            queryset = queryset.filter(scheme=scheme)

        minimum = request.query_params.get("min_risk")
        if minimum is not None:
            try:
                minimum = float(minimum)
            except ValueError:
                return Response({"detail": "min_risk должен быть числом от 0 до 1."}, status=status.HTTP_400_BAD_REQUEST)
            if not 0 <= minimum <= 1:
                return Response({"detail": "min_risk должен быть числом от 0 до 1."}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(risk_score__gte=minimum, risk_score__lte=1)

        limit_value = request.query_params.get("limit")
        try:
            limit = int(limit_value) if limit_value is not None else None
            offset = int(request.query_params.get("offset", 0))
        except ValueError:
            return Response({"detail": "limit и offset должны быть целыми числами."}, status=status.HTTP_400_BAD_REQUEST)

        if limit is not None and not 1 <= limit <= 200:
            return Response({"limit": "Допустимы значения от 1 до 200."}, status=400)
        if not 0 <= offset <= 2**63 - 1:
            return Response({"offset": "Укажите неотрицательное смещение."}, status=400)
        end = offset + limit if limit is not None else None
        items = queryset.order_by("-created_at", "-pk")[offset:end]
        return Response(AlertShortSerializer(items, many=True).data)


class AlertDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, alert_id):
        alert = get_object_or_404(FraudAlert, alert_id=alert_id)
        return Response(AlertFullSerializer(alert).data)


class AlertDecisionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, alert_id):
        alert = get_object_or_404(FraudAlert, alert_id=alert_id)
        serializer = AlertDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record_decision(
            alert=alert,
            analyst=request.user,
            status=serializer.validated_data["status"],
            comment=serializer.validated_data.get("comment", ""),
        )
        return Response({"status": "success", "message": "Решение сохранено"}, status=status.HTTP_200_OK)


class ReplayCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ReplayCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run = ReplayRun.objects.create(
            requested_by=request.user,
            start_time=serializer.validated_data["start_time"],
            end_time=serializer.validated_data["end_time"],
        )
        from .tasks import replay_events
        try:
            if not replay_events.app.conf.task_always_eager:
                workers = replay_events.app.control.inspect(timeout=2).registered() or {}
                if not any(replay_events.name in tasks for tasks in workers.values()):
                    raise RuntimeError("No replay worker available")
            replay_events.apply_async(args=[str(run.pk)], task_id=str(run.pk))
        except Exception:
            run.status = ReplayRun.Status.FAILED
            run.error = "Не удалось поставить задачу в очередь. Проверьте доступность Redis/Celery."
            run.finished_at = timezone.now()
            run.save(update_fields=["status", "error", "finished_at"])
            return Response(ReplayRunSerializer(run).data, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(
            {"task_id": str(run.pk), "status": "started"},
            status=status.HTTP_202_ACCEPTED,
        )


class ReplayDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, task_id):
        run = get_object_or_404(ReplayRun, pk=task_id)
        return Response(ReplayRunSerializer(run).data)


class ReplayStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, task_id):
        run = get_object_or_404(ReplayRun, pk=task_id)
        state = ReplayRun.Status
        # The worker reports milestones, not individual event percentages.
        progress, label = {
            state.QUEUED: (0, "running"),
            state.RUNNING: (1, "running"),
            state.SUCCEEDED: (100, "completed"),
            state.FAILED: (0, "failed"),
        }[run.status]
        result = {}
        if run.status == state.SUCCEEDED:
            result["found_groups"] = run.result.get("found_groups")
        return Response({"progress": progress, "status": label, "result": result})
