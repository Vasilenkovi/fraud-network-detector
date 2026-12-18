import math

from rest_framework import serializers

from .models import FraudAlert, ReplayRun


class AlertShortSerializer(serializers.ModelSerializer):
    id = serializers.CharField(source="alert_id", read_only=True)
    risk_score = serializers.SerializerMethodField()

    def get_risk_score(self, alert):
        score = alert.risk_score
        return score if score is not None and 0 <= score <= 1 else None

    class Meta:
        model = FraudAlert
        fields = ("id", "risk_score", "status", "reason", "created_at")


class AlertFullSerializer(AlertShortSerializer):
    features = serializers.SerializerMethodField()
    participants = serializers.SerializerMethodField()

    class Meta(AlertShortSerializer.Meta):
        fields = ("id", "risk_score", "status", "features", "participants")

    def get_features(self, alert):
        features = []
        for feature in alert.features or []:
            weight = feature.get("weight")
            if type(weight) not in (int, float) or not math.isfinite(weight):
                weight = None
            features.append({
                "name": feature["name"],
                "weight": weight,
                "description": feature["description"],
            })
        return features

    def get_participants(self, alert):
        roles = ("organizer", "transit", "victim", "device_user", "initiator", "recipient")
        return [
            {
                "client_id": participant["client_id"],
                "role": participant.get("role") if participant.get("role") in roles else None,
            }
            for participant in alert.participants or []
        ]


class AlertDecisionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=(FraudAlert.Status.CONFIRMED, FraudAlert.Status.REJECTED))
    comment = serializers.CharField(required=False, allow_blank=True, max_length=5000)

    def validate(self, attrs):
        if attrs["status"] == FraudAlert.Status.REJECTED and not attrs.get("comment", "").strip():
            raise serializers.ValidationError({"comment": "Комментарий обязателен при отклонении инцидента."})
        return attrs


class ReplayCreateSerializer(serializers.Serializer):
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()

    def validate(self, attrs):
        if attrs["end_time"] <= attrs["start_time"]:
            raise serializers.ValidationError({"end_time": "Время окончания должно быть позже времени начала."})
        return attrs


class ReplayRunSerializer(serializers.ModelSerializer):
    task_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = ReplayRun
        fields = ("task_id", "start_time", "end_time", "status", "result", "error", "created_at", "started_at", "finished_at")
