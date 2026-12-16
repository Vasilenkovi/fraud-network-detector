from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from api.models import FraudAlert
from events.fraud_detection import (
    detect_candidates,
    detect_and_persist,
    persist_candidates,
)
from events.models import EventLog


class FraudDetectionTestBase(TestCase):
    def setUp(self):
        self.base_time = timezone.now().replace(microsecond=0)

    def make_event(
        self,
        *,
        event_id,
        event_type,
        client_id,
        account_id,
        event_time,
        payload=None,
        source="test",
    ):
        return EventLog.objects.create(
            event_id=event_id,
            event_type=event_type,
            event_time=event_time,
            client_id=client_id,
            account_id=account_id,
            payload=payload or {},
            source=source,
        )

    def make_login(self, *, event_id, client_id, account_id, device_id, event_time):
        return self.make_event(
            event_id=event_id,
            event_type="login",
            client_id=client_id,
            account_id=account_id,
            event_time=event_time,
            payload={"device_id": device_id},
        )

    def make_transfer(
        self,
        *,
        event_id,
        client_id,
        account_id,
        target_account_id,
        event_time,
        amount=1000,
    ):
        return self.make_event(
            event_id=event_id,
            event_type="transfer",
            client_id=client_id,
            account_id=account_id,
            event_time=event_time,
            payload={
                "target_account_id": target_account_id,
                "amount": amount,
            },
        )


class DetectSharedDeviceTests(FraudDetectionTestBase):
    def test_detects_device_used_by_three_clients(self):
        device_id = "dev-1"
        for index in range(3):
            self.make_login(
                event_id=f"ev-{index}",
                client_id=f"client-{index}",
                account_id=f"acc-{index}",
                device_id=device_id,
                event_time=self.base_time + timedelta(seconds=index),
            )

        candidates = detect_candidates(EventLog.objects.all())

        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["scheme"], "shared_device")
        self.assertIn(device_id, candidate["graph_ref"]["device_ids"])
        self.assertEqual(len(candidate["graph_ref"]["client_ids"]), 3)
        self.assertEqual(len(candidate["participants"]), 3)

    def test_does_not_detect_two_clients(self):
        for index in range(2):
            self.make_login(
                event_id=f"ev-{index}",
                client_id=f"client-{index}",
                account_id=f"acc-{index}",
                device_id="dev-1",
                event_time=self.base_time + timedelta(seconds=index),
            )

        self.assertEqual(detect_candidates(EventLog.objects.all()), [])

    def test_same_client_multiple_logins_is_not_shared_device(self):
        for index in range(3):
            self.make_login(
                event_id=f"ev-{index}",
                client_id="client-1",
                account_id="acc-1",
                device_id="dev-1",
                event_time=self.base_time + timedelta(seconds=index),
            )

        self.assertEqual(detect_candidates(EventLog.objects.all()), [])


class DetectTransferSchemesTests(FraudDetectionTestBase):
    def seed_account_d_owner(self):
        # account_to_client строится по всем событиям:
        # для client-D нужен хотя бы один EventLog с его account_id.
        self.make_event(
            event_id="acc-d-owner",
            event_type="account_opened",
            client_id="client-D",
            account_id="acc-D",
            event_time=self.base_time,
            payload={},
        )

    def test_detects_fast_chain(self):
        self.seed_account_d_owner()

        self.make_transfer(
            event_id="t1",
            client_id="client-A",
            account_id="acc-A",
            target_account_id="acc-B",
            event_time=self.base_time,
        )
        self.make_transfer(
            event_id="t2",
            client_id="client-B",
            account_id="acc-B",
            target_account_id="acc-C",
            event_time=self.base_time + timedelta(seconds=1),
        )
        self.make_transfer(
            event_id="t3",
            client_id="client-C",
            account_id="acc-C",
            target_account_id="acc-D",
            event_time=self.base_time + timedelta(seconds=2),
        )

        candidates = detect_candidates(EventLog.objects.all())

        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["scheme"], "fast_chain")
        self.assertEqual(
            set(candidate["graph_ref"]["event_ids"]),
            {"t1", "t2", "t3"},
        )
        self.assertEqual(
            set(candidate["graph_ref"]["client_ids"]),
            {"client-A", "client-B", "client-C", "client-D"},
        )

    def test_does_not_detect_fast_chain_if_interval_exceeds_two_seconds(self):
        self.seed_account_d_owner()

        self.make_transfer(
            event_id="t1",
            client_id="client-A",
            account_id="acc-A",
            target_account_id="acc-B",
            event_time=self.base_time,
        )
        self.make_transfer(
            event_id="t2",
            client_id="client-B",
            account_id="acc-B",
            target_account_id="acc-C",
            event_time=self.base_time + timedelta(seconds=1),
        )
        self.make_transfer(
            event_id="t3",
            client_id="client-C",
            account_id="acc-C",
            target_account_id="acc-D",
            event_time=self.base_time + timedelta(seconds=10),
        )

        self.assertEqual(detect_candidates(EventLog.objects.all()), [])

    def test_detects_cycle_transfer(self):
        self.make_transfer(
            event_id="c1",
            client_id="client-A",
            account_id="acc-A",
            target_account_id="acc-B",
            event_time=self.base_time,
        )
        self.make_transfer(
            event_id="c2",
            client_id="client-B",
            account_id="acc-B",
            target_account_id="acc-C",
            event_time=self.base_time + timedelta(seconds=1),
        )
        self.make_transfer(
            event_id="c3",
            client_id="client-C",
            account_id="acc-C",
            target_account_id="acc-A",
            event_time=self.base_time + timedelta(seconds=2),
        )

        candidates = detect_candidates(EventLog.objects.all())

        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["scheme"], "cycle_transfer")
        self.assertEqual(
            set(candidate["graph_ref"]["client_ids"]),
            {"client-A", "client-B", "client-C"},
        )


class PersistCandidatesTests(FraudDetectionTestBase):
    def build_shared_device_candidates(self):
        for index in range(3):
            self.make_login(
                event_id=f"e{index}",
                client_id=f"c{index}",
                account_id=f"a{index}",
                device_id="dev-x",
                event_time=self.base_time + timedelta(seconds=index),
            )
        candidates = detect_candidates(EventLog.objects.all())
        self.assertEqual(len(candidates), 1)
        return candidates

    def test_persist_creates_alert(self):
        candidates = self.build_shared_device_candidates()

        result = persist_candidates(candidates)

        self.assertEqual(result, {"detected": 1, "created": 1, "updated": 0})
        alert = FraudAlert.objects.get()
        self.assertEqual(alert.scheme, "shared_device")
        self.assertEqual(alert.status, FraudAlert.Status.NEW)

    def test_persist_is_idempotent_by_fingerprint(self):
        candidates = self.build_shared_device_candidates()

        persist_candidates(candidates)
        result = persist_candidates(candidates)

        self.assertEqual(result, {"detected": 1, "created": 0, "updated": 1})
        self.assertEqual(FraudAlert.objects.count(), 1)


class DetectAndPersistTests(FraudDetectionTestBase):
    def test_filters_events_by_time_range(self):
        old_time = self.base_time - timedelta(hours=2)
        for index in range(3):
            self.make_login(
                event_id=f"old-{index}",
                client_id=f"c{index}",
                account_id=f"a{index}",
                device_id="dev-old",
                event_time=old_time + timedelta(seconds=index),
            )

        result = detect_and_persist(
            start_time=self.base_time - timedelta(hours=1),
            end_time=self.base_time + timedelta(hours=1),
        )

        self.assertEqual(result["detected"], 0)
        self.assertEqual(result["events_analyzed"], 0)
        self.assertIn("analyzed_at", result)
        self.assertEqual(FraudAlert.objects.count(), 0)

    def test_end_to_end_creates_alert_for_events_in_range(self):
        for index in range(3):
            self.make_login(
                event_id=f"ev-{index}",
                client_id=f"client-{index}",
                account_id=f"acc-{index}",
                device_id="dev-1",
                event_time=self.base_time + timedelta(seconds=index),
            )

        result = detect_and_persist(
            start_time=self.base_time - timedelta(minutes=1),
            end_time=self.base_time + timedelta(minutes=1),
        )

        self.assertEqual(result["detected"], 1)
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["events_analyzed"], 3)
        self.assertEqual(FraudAlert.objects.count(), 1)


class AnalyzeFraudCommandTests(FraudDetectionTestBase):
    def test_command_runs_and_prints_summary(self):
        for index in range(3):
            self.make_login(
                event_id=f"cmd-{index}",
                client_id=f"client-{index}",
                account_id=f"acc-{index}",
                device_id="dev-cmd",
                event_time=self.base_time + timedelta(seconds=index),
            )

        stdout = StringIO()
        call_command("analyze_fraud", stdout=stdout)

        output = stdout.getvalue()
        self.assertIn("Проанализировано событий: 3", output)
        self.assertIn("Обнаружено групп: 1", output)
        self.assertIn("Новых: 1; обновлено: 0", output)
        self.assertEqual(FraudAlert.objects.count(), 1)