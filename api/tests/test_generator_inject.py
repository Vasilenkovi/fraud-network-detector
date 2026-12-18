from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from unittest.mock import patch
from events.contracts import BaseEventSchema
from events.fraud_detection import detect_candidates


class EndpointTests(APITestCase):
    url = "/api/generator/inject/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=True)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "post"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))
        self.user.is_staff = False
        self.client.force_authenticate(self.user)
        self.assertEqual(getattr(self.client, method)(self.url).status_code, 403)


    @patch("api.inject.Producer")
    def test_delivery(self, producer):
        self.assertEqual(self.client.post(self.url, {"scheme_type": "other"}).status_code, 400)
        producer.assert_not_called()
        sender = producer.return_value
        sender.flush.return_value = 0
        for scheme in ("fast_chain", "cycle", "shared_device"):
            sender.reset_mock()
            response = self.client.post(self.url, {"scheme_type": scheme})
            self.assertEqual(response.status_code, 202)
            events = [BaseEventSchema.model_validate_json(call.kwargs["value"]).to_incoming_event()
                      for call in sender.produce.call_args_list]
            self.assertEqual([row["scheme"] for row in detect_candidates(events)],
                             ["cycle_transfer" if scheme == "cycle" else scheme])
        sender.flush.return_value = 1
        self.assertEqual(self.client.post(self.url, {"scheme_type": "cycle"}).status_code, 503)
    
    @patch("api.inject.Producer")
    def test_missing_scheme_type(self, producer):
        response = self.client.post(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("scheme_type", response.json())

        producer.assert_not_called()

    @patch("api.inject.Producer")
    def test_successful_response_matches_contract(self, producer):
        producer.return_value.flush.return_value = 0

        response = self.client.post(
            self.url,
            {"scheme_type": "shared_device"},
            format="json",
        )

        self.assertEqual(response.status_code, 202)

        data = response.json()

        self.assertEqual(set(data), {"status", "message"})
        self.assertEqual(data["status"], "accepted")
        self.assertIsInstance(data["message"], str)
        self.assertTrue(data["message"])

    @patch("api.inject.Producer")
    def test_delivery_callback_failure(self, producer):
        sender = producer.return_value
        sender.flush.return_value = 0

        def failed_delivery(*args, **kwargs):
            kwargs["on_delivery"](
                RuntimeError("Delivery failed"),
                None,
            )

        sender.produce.side_effect = failed_delivery

        response = self.client.post(
            self.url,
            {"scheme_type": "fast_chain"},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("detail", response.json())