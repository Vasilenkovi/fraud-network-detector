from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import ReplayRun


class EndpointTests(APITestCase):
    url = "/api/replay/"

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "tester",
            is_staff=False,
        )

        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)

        response = self.client.post(self.url)

        self.assertIn(response.status_code, (401, 403))

    @patch("api.tasks.replay_events.apply_async")
    @patch(
        "celery.app.control.Inspect.registered",
        return_value={"worker": ["api.replay_events"]},
    )
    def test_queue(self, registered, enqueue):
        self.assertEqual(
            self.client.post(self.url, {}).status_code,
            400,
        )

        data = {
            "start_time": "2026-01-01T00:00:00Z",
            "end_time": "2026-01-02T00:00:00Z",
        }

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 202)

        key = str(ReplayRun.objects.get().pk)

        self.assertEqual(response.json(), {
            "task_id": key,
            "status": "started",
        })

        enqueue.assert_called_once_with(
            args=[key],
            task_id=key,
        )

        enqueue.side_effect = RuntimeError()

        self.assertEqual(
            self.client.post(self.url, data).status_code,
            503,
        )

    @patch("api.tasks.replay_events.apply_async")
    @patch("celery.app.control.Inspect.registered")
    def test_invalid_replay_dates(self, registered, enqueue):
        cases = [
            {"start_time": "2026-01-01T00:00:00Z"},
            {"end_time": "2026-01-02T00:00:00Z"},
            {
                "start_time": "invalid",
                "end_time": "2026-01-02T00:00:00Z",
            },
            {
                "start_time": "2026-01-01T00:00:00Z",
                "end_time": "2026-01-01T00:00:00Z",
            },
        ]

        for data in cases:
            with self.subTest(data=data):
                response = self.client.post(
                    self.url,
                    data,
                    format="json",
                )

                self.assertEqual(response.status_code, 400)

        self.assertFalse(ReplayRun.objects.exists())
        registered.assert_not_called()
        enqueue.assert_not_called()

    @patch(
        "celery.app.control.Inspect.registered",
        return_value={"worker": ["api.replay_events"]},
    )
    def test_create_replay_success_mocks_celery(self, registered):
        start = timezone.now()
        end = start + timedelta(hours=1)

        with patch(
            "api.tasks.replay_events.apply_async"
        ) as apply_async:

            response = self.client.post(
                self.url,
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
            self.url,
            {
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    @patch(
        "celery.app.control.Inspect.registered",
        return_value={"worker": ["api.replay_events"]},
    )
    def test_create_replay_celery_failure_returns_503(self, registered):
        start = timezone.now()
        end = start + timedelta(hours=1)

        with patch(
            "api.tasks.replay_events.apply_async",
            side_effect=Exception("Redis is down"),
        ):
            response = self.client.post(
                self.url,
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