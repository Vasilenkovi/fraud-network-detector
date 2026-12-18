from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from datetime import timedelta
from django.utils import timezone
from api.models import FraudAlert
from events.models import EventLog
from django.utils.dateparse import parse_datetime


class EndpointTests(APITestCase):
    url = "/api/alerts/A/transactions/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=False)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "get"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))


    def test_subsecond_intervals(self):
        FraudAlert.objects.create(alert_id="A", fingerprint="a", graph_ref={"event_ids": ["b", "a", "c"]})
        now = timezone.now()
        for key, ms in [("a", 0), ("b", 500), ("c", 1750)]:
            EventLog.objects.create(event_id=key, event_type="transfer", client_id="client",
                                    account_id="src", event_time=now + timedelta(milliseconds=ms),
                                    payload={"target_account_id": "dst", "amount": 1})
        rows = self.client.get(self.url).json()
        self.assertEqual([row["time_diff_seconds"] for row in rows], [0, 0.5, 1.25])

    def test_transfers(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        FraudAlert.objects.create(alert_id="A", fingerprint="a", graph_ref={"event_ids": ["b", "a", "c"]})
        now = timezone.now()
        for key, seconds in [("b", 45), ("a", 0), ("c", 1), ("d", 2)]:
            EventLog.objects.create(event_id=key, event_type="login" if key == "c" else "transfer",
                                    event_time=now + timedelta(seconds=seconds), account_id="src",
                                    client_id="client", payload={"target_account_id": "dst", "amount": 12.5})
        rows = self.client.get(self.url).json()
        self.assertEqual([(r["event_id"], r["time_diff_seconds"]) for r in rows], [("a", 0), ("b", 45)])
        self.assertEqual(rows[1]["amount"], 12.5)
        
    def test_transaction_fields_and_equal_timestamps(self):
        FraudAlert.objects.create(
            alert_id="A",
            fingerprint="a",
            graph_ref={"event_ids": ["b", "a"]},
        )

        now = timezone.now()

        for key in ["a", "b"]:
            EventLog.objects.create(
                event_id=key,
                event_type="transfer",
                client_id="client",
                account_id="src",
                event_time=now,
                payload={
                    "target_account_id": "dst",
                    "amount": 100.5,
                },
            )

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

        rows = response.json()

        self.assertEqual(
            [row["event_id"] for row in rows],
            ["a", "b"],
        )

        for row in rows:
            self.assertEqual(
                set(row),
                {
                    "event_id",
                    "source_account",
                    "target_account",
                    "amount",
                    "timestamp",
                    "time_diff_seconds",
                },
            )
            self.assertEqual(row["source_account"], "src")
            self.assertEqual(row["target_account"], "dst")
            self.assertEqual(row["amount"], 100.5)
            self.assertEqual(parse_datetime(row["timestamp"]), now)
            self.assertEqual(row["time_diff_seconds"], 0)

    def test_no_matching_transactions(self):
        FraudAlert.objects.create(
            alert_id="A",
            fingerprint="a",
            graph_ref={"event_ids": ["unknown-event"]},
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])