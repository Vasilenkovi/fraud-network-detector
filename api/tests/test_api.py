from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from api.models import FraudAlert, FraudAlertDecision


class AlertApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="analyst", password="test-password-123")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.alert = FraudAlert.objects.create(
            alert_id="AL-TEST", fingerprint="a" * 64, scheme="shared_device",
            reason="Тестовое общее устройство", graph_ref={},
        )

    def test_list_requires_authentication(self):
        client = APIClient()
        response = client.get("/api/alerts/")
        self.assertEqual(response.status_code, 403)

    def test_list_returns_alert(self):
        response = self.client.get("/api/alerts/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(set(response.data[0]), {"id", "risk_score", "status", "reason", "created_at"})
        self.assertEqual(response.data[0]["id"], "AL-TEST")
        self.assertIsNone(response.data[0]["risk_score"])

    def test_list_filters_by_risk_and_status(self):
        for suffix, score, status in (
            ("high", 0.8, FraudAlert.Status.NEW),
            ("low", 0.3, FraudAlert.Status.NEW),
            ("confirmed", 0.9, FraudAlert.Status.CONFIRMED),
            ("invalid", 90, FraudAlert.Status.NEW),
        ):
            FraudAlert.objects.create(
                alert_id=suffix, fingerprint=suffix, scheme="shared_device", reason="Причина",
                risk_score=score, status=status,
            )
        response = self.client.get("/api/alerts/", {"min_risk": 0.8, "status": "new"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.data], ["high"])

    def test_list_rejects_invalid_minimum_risk(self):
        for value in ("", "word", "nan", "inf", "-0.1", "1.1"):
            with self.subTest(value=value):
                response = self.client.get("/api/alerts/", {"min_risk": value})
                self.assertEqual(response.status_code, 400)

    def test_detail_matches_contract_with_legacy_data(self):
        self.alert.features = [
            {"name": "shared_device", "description": "Устройство"},
            {"name": "transfer", "description": "Перевод", "weight": 0},
        ]
        self.alert.participants = [
            {"client_id": "C1", "role": "Участник"},
            {"client_id": "C2", "role": "victim"},
        ]
        self.alert.save(update_fields=["features", "participants"])
        response = self.client.get("/api/alerts/AL-TEST/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {
            "id": "AL-TEST", "risk_score": None, "status": "new",
            "features": [
                {"name": "shared_device", "description": "Устройство", "weight": None},
                {"name": "transfer", "description": "Перевод", "weight": 0},
            ],
            "participants": [
                {"client_id": "C1", "role": None},
                {"client_id": "C2", "role": "victim"},
            ],
        })

    def test_unknown_alert_returns_not_found(self):
        self.assertEqual(self.client.get("/api/alerts/AL-UNKNOWN/").status_code, 404)

    def test_rejected_decision_requires_comment(self):
        response = self.client.post(
            "/api/alerts/AL-TEST/decision/", {"status": "rejected", "comment": ""}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(FraudAlertDecision.objects.count(), 0)

    def test_confirmed_decision_is_audited(self):
        response = self.client.post(
            "/api/alerts/AL-TEST/decision/", {"status": "confirmed", "comment": "Проверено"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"status": "success", "message": "Решение сохранено"})
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, FraudAlert.Status.CONFIRMED)
        decision = FraudAlertDecision.objects.get(alert=self.alert)
        self.assertEqual(decision.analyst, self.user)
        self.assertEqual(decision.comment, "Проверено")

    def test_rejection_with_comment_updates_status(self):
        response = self.client.post(
            "/api/alerts/AL-TEST/decision/", {"status": "rejected", "comment": "Ложное срабатывание"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, FraudAlert.Status.REJECTED)
