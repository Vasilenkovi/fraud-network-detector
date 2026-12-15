from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from events.models import RejectedEvent


class EndpointTests(APITestCase):
    url = "/api/admin/rejected-events/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=True)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "get"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))
        self.user.is_staff = False
        self.client.force_authenticate(self.user)
        self.assertEqual(getattr(self.client, method)(self.url).status_code, 403)


    def test_log(self):
        self.assertEqual(self.client.get(self.url).json(), [])
        RejectedEvent.objects.create(raw="bad", reason="invalid", partition=0, offset=1, topic="events")
        row, = self.client.get(self.url).json()
        self.assertEqual(set(row), {"raw", "reason", "timestamp"})
        self.assertEqual(row["raw"], "bad")
