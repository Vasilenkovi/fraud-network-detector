from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from django.utils import timezone
from api.models import ReplayRun
from api.tasks import replay_events
from datetime import timedelta
from unittest.mock import patch
from api.models import FraudAlert
from events.models import EventLog


class EndpointTests(APITestCase):
    url = "/api/replay/00000000-0000-0000-0000-000000000001/status/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=False)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "get"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))


    def test_worker(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        now = timezone.now()
        run = ReplayRun.objects.create(id=self.url.split("/")[3], start_time=now, end_time=now)
        self.assertEqual(self.client.get(self.url).json()["status"], "running")
        replay_events.run(str(run.pk))
        self.assertEqual(self.client.get(self.url).json(), {
            "progress": 100, "status": "completed", "result": {"found_groups": []},
        })
        ReplayRun.objects.update(status="failed")
        self.assertEqual(self.client.get(self.url).json()["status"], "failed")

    def test_replay_progress(self):
        now = timezone.now()

        run = ReplayRun.objects.create(
            id=self.url.split("/")[3],
            start_time=now,
            end_time=now + timedelta(hours=1),
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "progress": 0,
            "status": "running",
            "result": {},
        })

        run.status = ReplayRun.Status.RUNNING
        run.save(update_fields=["status"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "progress": 1,
            "status": "running",
            "result": {},
        })

    def test_replay_returns_detected_group(self):
        now = timezone.now()

        run = ReplayRun.objects.create(
            id=self.url.split("/")[3],
            start_time=now,
            end_time=now + timedelta(seconds=10),
        )

        for index, key in enumerate("abcd"):
            EventLog.objects.create(
                event_id=key,
                event_time=now + timedelta(seconds=index),
                client_id=key,
                account_id=key,
                event_type="transfer" if index < 3 else "login",
                payload={
                    "target_account_id": chr(ord(key) + 1),
                    "amount": 100,
                } if index < 3 else {},
            )

        EventLog.objects.create(
            event_id="outside-period",
            event_time=now - timedelta(days=1),
            client_id="other",
            account_id="other",
            event_type="login",
            payload={},
        )

        replay_events.run(str(run.pk))

        run.refresh_from_db()

        self.assertEqual(run.status, ReplayRun.Status.SUCCEEDED)
        self.assertEqual(run.result["events_analyzed"], 4)
        self.assertIsNotNone(run.started_at)
        self.assertIsNotNone(run.finished_at)

        alert = FraudAlert.objects.get()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "progress": 100,
            "status": "completed",
            "result": {
                "found_groups": [alert.alert_id],
            },
        })

    @patch("api.tasks.detect_and_persist",
           side_effect=RuntimeError("Analysis failed"))
    def test_replay_worker_failure(self, detector):
        now = timezone.now()

        run = ReplayRun.objects.create(
            id=self.url.split("/")[3],
            start_time=now,
            end_time=now + timedelta(hours=1),
        )

        with self.assertRaises(RuntimeError):
            replay_events.run(str(run.pk))

        run.refresh_from_db()

        self.assertEqual(run.status, ReplayRun.Status.FAILED)
        self.assertEqual(run.error, "Analysis failed")
        self.assertIsNotNone(run.started_at)
        self.assertIsNotNone(run.finished_at)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "progress": 0,
            "status": "failed",
            "result": {},
        })