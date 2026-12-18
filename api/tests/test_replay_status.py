from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from django.utils import timezone
from api.models import ReplayRun
from api.tasks import replay_events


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
