from .base import ApiTestBase


class AlertDetailEndpointTests(ApiTestBase):
    def test_not_found_returns_404(self):
        response = self.client.get(
            "/api/alerts/UNKNOWN/"
        )

        self.assertEqual(response.status_code, 404)

    def test_returns_full_alert_and_sanitizes_fields(self):
        alert = self.make_alert(
            alert_id="AL-1",
            fingerprint="fp1",
            risk_score=0.91,
            features=[
                {
                    "name": "shared_device",
                    "weight": 0.35,
                    "description": "3 клиента с одного устройства",
                },
                {
                    "name": "bad_weight",
                    "weight": "not-a-number",
                    "description": "Некорректный вес",
                },
            ],
            participants=[
                {
                    "client_id": "C1",
                    "role": "organizer",
                },
                {
                    "client_id": "C2",
                    "role": "unknown_role",
                },
            ],
        )

        response = self.client.get(
            f"/api/alerts/{alert.alert_id}/"
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(data["id"], "AL-1")
        self.assertEqual(data["risk_score"], 0.91)
        self.assertEqual(data["features"][0]["weight"], 0.35)
        self.assertIsNone(data["features"][1]["weight"])

        self.assertEqual(
            data["participants"][0]["role"],
            "organizer",
        )

        self.assertIsNone(
            data["participants"][1]["role"]
        )

    def test_detail_requires_authentication(self):
        alert = self.make_alert()

        self.client.force_authenticate(user=None)

        response = self.client.get(
            f"/api/alerts/{alert.alert_id}/"
        )

        self.assertEqual(response.status_code, 403)