from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from unittest.mock import patch
from api.models import ReplayRun


class EndpointTests(APITestCase):
    url = "/api/replay/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=False)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "post"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))


    @patch("api.tasks.replay_events.apply_async")
    @patch("celery.app.control.Inspect.registered", return_value={"worker": ["api.replay_events"]})
    def test_queue(self, registered, enqueue):
        self.assertEqual(self.client.post(self.url, {}).status_code, 400)
        data = {"start_time": "2026-01-01T00:00:00Z", "end_time": "2026-01-02T00:00:00Z"}
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 202)
        key = str(ReplayRun.objects.get().pk)
        self.assertEqual(response.json(), {"task_id": key, "status": "started"})
        enqueue.assert_called_once_with(args=[key], task_id=key)
        enqueue.side_effect = RuntimeError()
        self.assertEqual(self.client.post(self.url, data).status_code, 503)
