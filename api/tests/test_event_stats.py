from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from unittest.mock import patch
from django.utils import timezone
from events.contracts import IncomingEvent
from events.sink import DjangoEventSink
from api.models import FraudAlert
from events.models import EventLog, RejectedEvent


class EndpointTests(APITestCase):
    url = "/api/stats/"

    def test_empty_statistics(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(response.json(), {
            "alerts": {
                "new": 0,
                "in_review": 0,
                "confirmed": 0,
                "rejected": 0,
            },
            "events": {
                "received": 0,
                "rejected": 0,
                "duplicates": 0,
            },
        })

    def test_statistics_with_data(self):
        for status, count in [
            ("new", 1),
            ("in_review", 2),
            ("confirmed", 3),
            ("rejected", 4),
        ]:
            for index in range(count):
                FraudAlert.objects.create(
                    alert_id=f"{status}-{index}",
                    fingerprint=f"{status}-{index}",
                    status=status,
                    scheme="shared_device",
                )

        for index in range(3):
            EventLog.objects.create(
                event_id=f"event-{index}",
                event_type="login",
                event_time=timezone.now(),
                client_id="client",
                account_id="account",
                payload={},
            )

        for index in range(2):
            RejectedEvent.objects.create(
                raw="invalid event",
                reason="validation error",
                partition=0,
                offset=index,
                topic="events",
            )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(response.json(), {
            "alerts": {
                "new": 1,
                "in_review": 2,
                "confirmed": 3,
                "rejected": 4,
            },
            "events": {
                "received": 3,
                "rejected": 2,
                "duplicates": 0,
            },
        })

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=False)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "get"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))


    @patch("events.sink.Neo4jGraphClient")
    def test_duplicates(self, graph):
        item = IncomingEvent("id", "login", timezone.now(), "client", "account", {})
        sink = DjangoEventSink()
        sink.save_batch([item, item])
        sink.save_batch([item])
        response = self.client.get(self.url).json()
        self.assertEqual(response["events"], {"received": 1, "duplicates": 2, "rejected": 0})
        self.assertEqual(response["alerts"], dict.fromkeys(["new", "in_review", "confirmed", "rejected"], 0))
