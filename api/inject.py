import json
from time import time_ns
from uuid import uuid4

from confluent_kafka import KafkaException, Producer
from django.conf import settings
from rest_framework import serializers
from rest_framework.permissions import BasePermission, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from main import make_event


class Injection(serializers.Serializer):
    scheme_type = serializers.ChoiceField(choices=["fast_chain", "shared_device", "cycle"])


def scenario(scheme):
    clients = [{"client_id": str(uuid4()), "account_id": str(uuid4())} for _ in range(4)]
    if scheme == "shared_device":
        device = str(uuid4())
        return [make_event("login", client, device=device) for client in clients[:3]]

    # Logins establish account ownership, including the last recipient.
    events = [make_event("login", client) for client in clients]
    end = time_ns() // 1_000_000
    targets = [1, 2, 0 if scheme == "cycle" else 3]
    for index, target in enumerate(targets):
        event = make_event("transfer", clients[index], target_account=clients[target]["account_id"], amount=1000)
        event["timestamp"] = end - (2 - index) * 500
        events.append(event)
    return events


class CanInject(BasePermission):
    def has_permission(self, request, view):
        return request.user.has_perm("api.inject_scenario")


class InjectView(APIView):
    permission_classes = [IsAdminUser | CanInject]

    def post(self, request):
        form = Injection(data=request.data)
        form.is_valid(raise_exception=True)
        scheme = form.validated_data["scheme_type"]
        failures = []

        def delivered(error, message):
            if error is not None:
                failures.append(error)

        try:
            producer = Producer({
                "bootstrap.servers": settings.KAFKA["BOOTSTRAP_SERVERS"],
                "message.timeout.ms": 5000,
                "enable.idempotence": True,
            })
            key = uuid4().bytes
            for event in scenario(scheme):
                producer.produce(settings.KAFKA["TOPIC"], key=key, value=json.dumps(event).encode(),
                                 on_delivery=delivered)
            if producer.flush(6) or failures:
                return Response({"detail": "Доставка всех событий не подтверждена."}, status=503)
        except (KafkaException, BufferError, RuntimeError, ValueError):
            return Response({"detail": "Не удалось отправить события в Kafka."}, status=503)
        return Response({"status": "accepted", "message": f"Схема {scheme} внедрена в поток"}, status=202)
