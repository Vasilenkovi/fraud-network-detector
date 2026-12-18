from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import FraudAlert, FraudAlertDecision, ReplayRun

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


class AlertListEndpointTests(ApiTestBase):
    def test_requires_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/alerts/")
        self.assertEqual(response.status_code, 403)

    def test_returns_ordered_list(self):
        first = self.make_alert(alert_id="AL-1", fingerprint="fp1")
        second = self.make_alert(alert_id="AL-2", fingerprint="fp2")

        FraudAlert.objects.filter(pk=first.pk).update(
            created_at=timezone.now() - timedelta(days=1)
        )
        FraudAlert.objects.filter(pk=second.pk).update(
            created_at=timezone.now()
        )

        response = self.client.get("/api/alerts/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual([item["id"] for item in data], ["AL-2", "AL-1"])
        self.assertEqual(data[0]["risk_score"], 0.9)

    def test_filters_by_status_scheme_and_min_risk(self):
        self.make_alert(
            alert_id="AL-1", fingerprint="fp1",
            status=FraudAlert.Status.NEW,
            scheme="shared_device",
            risk_score=0.9,
        )
        self.make_alert(
            alert_id="AL-2", fingerprint="fp2",
            status=FraudAlert.Status.CONFIRMED,
            scheme="fast_chain",
            risk_score=0.5,
        )
        self.make_alert(
            alert_id="AL-3", fingerprint="fp3",
            status=FraudAlert.Status.NEW,
            scheme="shared_device",
            risk_score=None,
        )

        response = self.client.get(
            "/api/alerts/?status=new&scheme=shared_device&min_risk=0.8"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()], ["AL-1"])

    def test_limit_and_offset(self):
        for index in range(3):
            alert = self.make_alert(
                alert_id=f"AL-{index}",
                fingerprint=f"fp-{index}",
            )
            FraudAlert.objects.filter(pk=alert.pk).update(
                created_at=timezone.now() + timedelta(seconds=index)
            )

        response = self.client.get("/api/alerts/?limit=1&offset=1")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["id"], "AL-1")

    def test_invalid_query_params_return_400(self):
        urls = [
            "/api/alerts/?status=bogus",
            "/api/alerts/?min_risk=abc",
            "/api/alerts/?min_risk=-0.1",
            "/api/alerts/?min_risk=1.1",
            "/api/alerts/?limit=abc",
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 400)


class AlertDetailEndpointTests(ApiTestBase):
    def test_not_found_returns_404(self):
        response = self.client.get("/api/alerts/UNKNOWN/")
        self.assertEqual(response.status_code, 404)

    def test_returns_full_alert_and_sanitizes_fields(self):
        alert = self.make_alert(
            alert_id="AL-1",
            fingerprint="fp1",
            risk_score=0.91,
            features=[
                {
                    "name": "shared_device",
                    "weight": 0.35,
                    "description": "3 клиента с одного устройства",
                },
                {
                    "name": "bad_weight",
                    "weight": "not-a-number",
                    "description": "Некорректный вес",
                },
            ],
            participants=[
                {"client_id": "C1", "role": "organizer"},
                {"client_id": "C2", "role": "unknown_role"},
            ],
        )

        response = self.client.get(f"/api/alerts/{alert.alert_id}/")
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(data["id"], "AL-1")
        self.assertEqual(data["risk_score"], 0.91)
        self.assertEqual(data["features"][0]["weight"], 0.35)
        self.assertIsNone(data["features"][1]["weight"])
        self.assertEqual(data["participants"][0]["role"], "organizer")
        self.assertIsNone(data["participants"][1]["role"])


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
            {"status": "confirmed", "comment": "Подтверждаю"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"status": "success", "message": "Решение сохранено"},
        )

        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, FraudAlert.Status.CONFIRMED)

        decision = FraudAlertDecision.objects.get(alert=self.alert)
        self.assertEqual(decision.analyst, self.user)
        self.assertEqual(decision.status, FraudAlert.Status.CONFIRMED)
        self.assertEqual(decision.comment, "Подтверждаю")

    def test_reject_with_comment_updates_alert(self):
        response = self.client.post(
            "/api/alerts/AL-1/decision/",
            {"status": "rejected", "comment": "Ложное срабатывание"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)

        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, FraudAlert.Status.REJECTED)


class ReplayEndpointTests(ApiTestBase):
    @patch("celery.app.control.Inspect.registered", return_value={"worker": ["api.replay_events"]})
    def test_create_replay_success_mocks_celery(self, registered):
        start = timezone.now()
        end = start + timedelta(hours=1)

        with patch("api.tasks.replay_events.apply_async") as apply_async:
            response = self.client.post(
                "/api/replay/",
                {
                    "start_time": start.isoformat(),
                    "end_time": end.isoformat(),
                },
                format="json",
            )

        self.assertEqual(response.status_code, 202)
        data = response.json()
        self.assertIn("task_id", data)

        run = ReplayRun.objects.get(pk=data["task_id"])
        self.assertEqual(run.requested_by, self.user)
        self.assertEqual(run.status, ReplayRun.Status.QUEUED)

        apply_async.assert_called_once_with(
            args=[str(run.pk)],
            task_id=str(run.pk),
        )

    def test_create_replay_invalid_period_returns_400(self):
        start = timezone.now()
        end = start - timedelta(hours=1)

        response = self.client.post(
            "/api/replay/",
            {
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    @patch("celery.app.control.Inspect.registered", return_value={"worker": ["api.replay_events"]})
    def test_create_replay_celery_failure_returns_503(self, registered):
        start = timezone.now()
        end = start + timedelta(hours=1)

        with patch(
            "api.tasks.replay_events.apply_async",
            side_effect=Exception("Redis is down"),
        ):
            response = self.client.post(
                "/api/replay/",
                {
                    "start_time": start.isoformat(),
                    "end_time": end.isoformat(),
                },
                format="json",
            )

        self.assertEqual(response.status_code, 503)

        run = ReplayRun.objects.get(requested_by=self.user)
        self.assertEqual(run.status, ReplayRun.Status.FAILED)
        self.assertTrue(run.error)
        self.assertIsNotNone(run.finished_at)

    def test_replay_detail_returns_task(self):
        run = ReplayRun.objects.create(
            requested_by=self.user,
            start_time=timezone.now(),
            end_time=timezone.now() + timedelta(hours=1),
        )

        response = self.client.get(f"/api/replay/{run.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["task_id"], str(run.pk))

    def test_replay_detail_not_found_returns_404(self):
        response = self.client.get(
            "/api/replay/00000000-0000-0000-0000-000000000000/"
        )
        self.assertEqual(response.status_code, 404)
