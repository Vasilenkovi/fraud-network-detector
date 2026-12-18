from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from api.models import RuleThreshold


class EndpointTests(APITestCase):
    url = "/api/admin/thresholds/"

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


    def test_limits(self):
        RuleThreshold.objects.create(rule_name="shared_device", value=5)
        self.assertEqual(self.client.get(self.url).json(), [
            {"rule_name": "shared_device", "value": 5},
            {"rule_name": "fast_chain_seconds", "value": 2},
        ])

    def test_default_thresholds(self):
        self.assertFalse(RuleThreshold.objects.exists())

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        expected = [
            {"rule_name": name, "value": value}
            for name, value in RuleThreshold.DEFAULTS.items()
        ]

        self.assertCountEqual(response.json(), expected)