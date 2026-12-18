from datetime import timedelta

from django.utils import timezone

from api.models import FraudAlert
from .base import ApiTestBase


class AlertListEndpointTests(ApiTestBase):
    def test_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get("/api/alerts/")

        self.assertEqual(response.status_code, 403)

    def test_returns_ordered_list(self):
        first = self.make_alert(
            alert_id="AL-1",
            fingerprint="fp1",
        )

        second = self.make_alert(
            alert_id="AL-2",
            fingerprint="fp2",
        )

        FraudAlert.objects.filter(pk=first.pk).update(
            created_at=timezone.now() - timedelta(days=1)
        )

        FraudAlert.objects.filter(pk=second.pk).update(
            created_at=timezone.now()
        )

        response = self.client.get("/api/alerts/")

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(
            [item["id"] for item in data],
            ["AL-2", "AL-1"],
        )

        self.assertEqual(data[0]["risk_score"], 0.9)

    def test_filters_by_status_scheme_and_min_risk(self):
        self.make_alert(
            alert_id="AL-1",
            fingerprint="fp1",
            status=FraudAlert.Status.NEW,
            scheme="shared_device",
            risk_score=0.9,
        )

        self.make_alert(
            alert_id="AL-2",
            fingerprint="fp2",
            status=FraudAlert.Status.CONFIRMED,
            scheme="fast_chain",
            risk_score=0.5,
        )

        self.make_alert(
            alert_id="AL-3",
            fingerprint="fp3",
            status=FraudAlert.Status.NEW,
            scheme="shared_device",
            risk_score=None,
        )

        response = self.client.get(
            "/api/alerts/?status=new&scheme=shared_device&min_risk=0.8"
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            [item["id"] for item in response.json()],
            ["AL-1"],
        )

    def test_limit_and_offset(self):
        for index in range(3):
            alert = self.make_alert(
                alert_id=f"AL-{index}",
                fingerprint=f"fp-{index}",
            )

            FraudAlert.objects.filter(pk=alert.pk).update(
                created_at=timezone.now() + timedelta(seconds=index)
            )

        response = self.client.get(
            "/api/alerts/?limit=1&offset=1"
        )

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

    def test_min_risk_boundaries(self):
        for key, risk in [
            ("zero", 0.0),
            ("maximum", 1.0),
            ("unknown", None),
        ]:
            self.make_alert(
                alert_id=key,
                fingerprint=key,
                risk_score=risk,
            )

        response = self.client.get(
            "/api/alerts/?min_risk=0"
        )

        self.assertEqual(response.status_code, 200)

        self.assertCountEqual(
            [item["id"] for item in response.json()],
            ["zero", "maximum"],
        )

        response = self.client.get(
            "/api/alerts/?min_risk=1"
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            [item["id"] for item in response.json()],
            ["maximum"],
        )