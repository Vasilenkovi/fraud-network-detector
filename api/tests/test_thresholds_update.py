from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from django.utils import timezone
from events.models import EventLog
from events.fraud_detection import detect_and_persist


class EndpointTests(APITestCase):
    url = "/api/admin/thresholds/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=True)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "put"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))
        self.user.is_staff = False
        self.client.force_authenticate(self.user)
        self.assertEqual(getattr(self.client, method)(self.url).status_code, 403)


    def test_detection(self):
        data = {"rule_name": "shared_device", "new_value": 1}
        self.assertEqual(self.client.put(self.url, data).status_code, 400)
        for key in ["a", "b"]:
            EventLog.objects.create(event_id=key, event_type="login", client_id=key,
                                    event_time=timezone.now(), account_id=key, payload={"device_id": "d"})
        self.assertEqual(detect_and_persist()["detected"], 0)
        data["new_value"] = 2
        self.assertEqual(self.client.put(self.url, data).json()["status"], "success")
        self.assertEqual(detect_and_persist()["detected"], 1)
