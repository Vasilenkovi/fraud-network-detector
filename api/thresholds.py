from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import RuleThreshold


class ThresholdsView(APIView):
    permission_classes = [IsAdminUser]
