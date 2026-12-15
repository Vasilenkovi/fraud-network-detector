from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from unittest.mock import patch
from django.utils import timezone
from events.contracts import IncomingEvent
from events.sink import DjangoEventSink


class EndpointTests(APITestCase):
    url = "/api/stats/"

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
