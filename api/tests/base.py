from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from api.models import FraudAlert

User = get_user_model()


class ApiTestBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="analyst",
            password="testpass123",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def make_alert(self, **kwargs):
        defaults = {
            "alert_id": "AL-001",
            "fingerprint": "fp-001",
            "scheme": "shared_device",
            "risk_score": 0.9,
            "status": FraudAlert.Status.NEW,
            "reason": "Тестовая причина",
            "features": [],
            "participants": [],
            "graph_ref": {},
        }

        defaults.update(kwargs)
        return FraudAlert.objects.create(**defaults)