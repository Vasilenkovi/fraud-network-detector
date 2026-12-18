from api.models import FraudAlert, FraudAlertDecision
from .base import ApiTestBase


class AlertDecisionEndpointTests(ApiTestBase):
    def setUp(self):
        super().setUp()

        self.alert = self.make_alert(
            alert_id="AL-1",
            fingerprint="fp1",
            status=FraudAlert.Status.NEW,
        )

    def test_reject_without_comment_returns_400(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {"status": "rejected"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("comment", response.json())

    def test_invalid_status_returns_400(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {"status": "new"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_confirm_creates_decision_and_updates_alert(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {
                "status": "confirmed",
                "comment": "Подтверждаю",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json(),
            {
                "status": "success",
                "message": "Решение сохранено",
            },
        )

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.CONFIRMED,
        )

        decision = FraudAlertDecision.objects.get(
            alert=self.alert
        )

        self.assertEqual(decision.analyst, self.user)

        self.assertEqual(
            decision.status,
            FraudAlert.Status.CONFIRMED,
        )

        self.assertEqual(decision.comment, "Подтверждаю")

    def test_reject_with_comment_updates_alert(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {
                "status": "rejected",
                "comment": "Ложное срабатывание",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.REJECTED,
        )

    def test_decision_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {"status": "confirmed"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(FraudAlertDecision.objects.exists())

    def test_decision_unknown_alert(self):
        response = self.client.post(
            "/api/alerts/UNKNOWN/decision/",
            {"status": "confirmed"},
            format="json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(FraudAlertDecision.objects.exists())

    def test_confirm_without_comment(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {"status": "confirmed"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.CONFIRMED,
        )

        decision = FraudAlertDecision.objects.get(
            alert=self.alert
        )

        self.assertEqual(decision.comment, "")
        self.assertEqual(decision.analyst, self.user)

    def test_comment_length_boundary(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {
                "status": "rejected",
                "comment": "x" * 5001,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("comment", response.json())
        self.assertFalse(FraudAlertDecision.objects.exists())

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.NEW,
        )

        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {
                "status": "rejected",
                "comment": "x" * 5000,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        decision = FraudAlertDecision.objects.get(
            alert=self.alert
        )

        self.assertEqual(len(decision.comment), 5000)

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.REJECTED,
        )