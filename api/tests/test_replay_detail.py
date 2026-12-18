from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from api.models import ReplayRun
from .base import ApiTestBase


class ReplayDetailEndpointTests(ApiTestBase):
    def test_replay_detail_returns_task(self):
        run = ReplayRun.objects.create(
            requested_by=self.user,
            start_time=timezone.now(),
            end_time=timezone.now() + timedelta(hours=1),
        )

        response = self.client.get(
            f"/api/replay/{run.pk}/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["task_id"], str(run.pk))

    def test_replay_detail_not_found_returns_404(self):
        response = self.client.get(
            "/api/replay/00000000-0000-0000-0000-000000000000/"
        )

        self.assertEqual(response.status_code, 404)

    def test_replay_detail_requires_authentication(self):
        run = ReplayRun.objects.create(
            requested_by=self.user,
            start_time=timezone.now(),
            end_time=timezone.now() + timedelta(hours=1),
        )

        self.client.force_authenticate(user=None)

        response = self.client.get(
            f"/api/replay/{run.pk}/"
        )

        self.assertEqual(response.status_code, 403)

    def test_replay_detail_response_structure(self):
        start = timezone.now()
        end = start + timedelta(hours=1)

        run = ReplayRun.objects.create(
            requested_by=self.user,
            start_time=start,
            end_time=end,
            status=ReplayRun.Status.SUCCEEDED,
            result={"found_groups": ["AL-001"]},
            error="",
            started_at=start,
            finished_at=end,
        )

        response = self.client.get(
            f"/api/replay/{run.pk}/"
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(set(data), {
            "task_id",
            "start_time",
            "end_time",
            "status",
            "result",
            "error",
            "created_at",
            "started_at",
            "finished_at",
        })

        self.assertEqual(data["task_id"], str(run.pk))
        self.assertEqual(data["status"], "succeeded")

        self.assertEqual(
            data["result"],
            {"found_groups": ["AL-001"]},
        )

        self.assertEqual(data["error"], "")

        self.assertEqual(
            parse_datetime(data["start_time"]),
            start,
        )

        self.assertEqual(
            parse_datetime(data["end_time"]),
            end,
        )

        self.assertEqual(
            parse_datetime(data["created_at"]),
            run.created_at,
        )

        self.assertEqual(
            parse_datetime(data["started_at"]),
            start,
        )

        self.assertEqual(
            parse_datetime(data["finished_at"]),
            end,
        )