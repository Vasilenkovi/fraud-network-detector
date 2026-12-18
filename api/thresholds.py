from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import RuleThreshold


class ThresholdUpdate(serializers.Serializer):
    rule_name = serializers.ChoiceField(choices=list(RuleThreshold.DEFAULTS))
    new_value = serializers.IntegerField(min_value=1, max_value=2147483647)

    def validate(self, attrs):
        if attrs["rule_name"] == "shared_device" and attrs["new_value"] < 2:
            raise serializers.ValidationError({"new_value": "Нужно минимум два клиента."})
        return attrs


class ThresholdsView(APIView):
    def put(self, request):
        form = ThresholdUpdate(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        RuleThreshold.objects.update_or_create(
            rule_name=data["rule_name"], defaults={"value": data["new_value"]},
        )
        return Response({"status": "success", "message": "Порог обновлен"})

    permission_classes = [IsAdminUser]

    def get(self, request):
        return Response([{"rule_name": key, "value": value} for key, value in RuleThreshold.current().items()])
