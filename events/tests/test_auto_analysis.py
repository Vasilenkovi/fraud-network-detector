from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from events.auto_analysis import analyze_new_events
from events.fraud_detection import detect_and_persist
from events.models import EventLog
from api.models import FraudAlert


class AutoAnalysisTests(TestCase):
    def transfer(self, sender, target, second):
        EventLog.objects.create(
            event_id=sender, event_type="transfer", client_id=sender, account_id=sender,
            event_time=self.start + timedelta(seconds=second),
            payload={"target_account_id": target},
        )

    def setUp(self):
        self.start = timezone.now() - timedelta(days=1)

    def test_late_transfer_completes_cycle_across_batches(self):
        self.assertIsNone(analyze_new_events())
        self.transfer("a", "b", 0)
        self.transfer("c", "a", 2)
        self.assertEqual(analyze_new_events()["created"], 0)
        self.transfer("b", "c", 1)
        self.assertEqual(analyze_new_events()["created"], 1)
        self.assertIsNone(analyze_new_events())

    def test_failure_does_not_skip_retry(self):
        self.transfer("a", "b", 0)
        with patch("events.auto_analysis.persist_candidates", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                analyze_new_events()
        self.assertEqual(analyze_new_events()["events_analyzed"], 1)

    def login(self, account, device):
        EventLog.objects.create(
            event_id="login-" + account, event_type="login", client_id=account,
            account_id=account, event_time=self.start + timedelta(days=1),
            payload={"device_id": device},
        )

    def test_only_new_transfer_and_two_related_old_transfers(self):
        self.transfer("x", "y", 0)
        self.transfer("a", "b", 0)
        self.transfer("b", "c", 1)
        analyze_new_events()
        self.transfer("c", "a", 2)
        result = analyze_new_events()
        self.assertEqual((result["events_analyzed"], result["history_events"]), (1, 2))
        self.assertEqual(FraudAlert.objects.get().graph_ref["event_ids"], ["a", "b", "c"])
        self.login("unrelated", "other")
        self.assertEqual(analyze_new_events()["detected"], 0)
        self.assertIsNone(analyze_new_events())
        self.assertEqual(detect_and_persist(self.start, self.start + timedelta(seconds=1))["detected"], 0)
        self.assertEqual(detect_and_persist(self.start, self.start + timedelta(seconds=2))["updated"], 1)

    def test_old_recipient_and_late_recipient(self):
        self.login("d", "first")
        analyze_new_events()
        for prefix in ("", "late"):
            for i, (src, dst) in enumerate(zip("abc", "bcd")):
                self.transfer(prefix + src, prefix + dst, i)
        self.assertEqual(analyze_new_events()["created"], 1)
        self.login("lated", "second")
        self.assertEqual(analyze_new_events()["created"], 1)

    def test_device_across_batches(self):
        for account in "abc":
            self.login(account, "same")
        self.assertEqual(analyze_new_events(batch_size=2)["detected"], 0)
        self.assertEqual(analyze_new_events()["created"], 1)
        self.assertEqual(FraudAlert.objects.get().scheme, "shared_device")
