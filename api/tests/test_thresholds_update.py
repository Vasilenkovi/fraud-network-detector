from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from django.utils import timezone
from events.models import EventLog
from events.fraud_detection import detect_and_persist
from api.models import RuleThreshold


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

    def test_invalid_threshold_data(self):
        RuleThreshold.objects.create(
            rule_name="fast_chain_seconds",
            value=5,
        )

        cases = [
            {},
            {"rule_name": "fast_chain_seconds"},
            {"new_value": 5},
            {"rule_name": "unknown", "new_value": 5},
            {"rule_name": "fast_chain_seconds", "new_value": 0},
            {"rule_name": "fast_chain_seconds", "new_value": -1},
            {"rule_name": "fast_chain_seconds", "new_value": "abc"},
            {
                "rule_name": "fast_chain_seconds",
                "new_value": 2147483648,
            },
        ]

        for data in cases:
            with self.subTest(data=data):
                response = self.client.put(
                    self.url,
                    data,
                    format="json",
                )

                self.assertEqual(response.status_code, 400)

        threshold = RuleThreshold.objects.get(
            rule_name="fast_chain_seconds"
        )

        self.assertEqual(threshold.value, 5)
        self.assertEqual(RuleThreshold.objects.count(), 1)

    def test_threshold_update_and_read(self):
        for value in [1, 10]:
            response = self.client.put(
                self.url,
                {
                    "rule_name": "fast_chain_seconds",
                    "new_value": value,
                },
                format="json",
            )

            self.assertEqual(response.status_code, 200)

            self.assertEqual(response.json(), {
                "status": "success",
                "message": "Порог обновлен",
            })

            threshold = RuleThreshold.objects.get(
                rule_name="fast_chain_seconds"
            )

            self.assertEqual(threshold.value, value)

        self.assertEqual(RuleThreshold.objects.count(), 1)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            {
                "rule_name": "fast_chain_seconds",
                "value": 10,
            },
            response.json(),
        )