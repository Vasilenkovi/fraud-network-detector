from datetime import timedelta
from importlib import import_module
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone
from neo4j.exceptions import ServiceUnavailable

from api.models import FraudAlert, ReplayRun
from events.fraud_detection import detect_and_persist
from events.models import EventLog


class CriticalPathTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("analyst")
        self.client.force_login(self.user)
        self.now = timezone.now()
        for i, key in enumerate("abcd"):
            EventLog.objects.create(
                event_id=key, event_time=self.now + timedelta(seconds=i), client_id=key,
                account_id=key, event_type="transfer" if i < 3 else "login",
                payload={"target_account_id": chr(ord(key) + 1), "amount": 100} if i < 3 else {},
            )
        detect_and_persist()
        self.alert = FraudAlert.objects.get()
        self.api = f"/api/alerts/{self.alert.alert_id}/"
        self.card = f"/investigations/{self.alert.alert_id}/"

    def test_analysis_and_timeline(self):
        data = self.client.get(self.api).json()
        self.assertEqual(data["risk_score"], 0.75)
        self.assertEqual(data["features"][0]["weight"], 0.75)
        self.assertEqual([p["role"] for p in data["participants"]],
                         ["initiator", "transit", "transit", "recipient"])
        timeline = self.api + "transactions/"
        self.assertContains(self.client.get(self.card), timeline)
        self.assertEqual([row["time_diff_seconds"] for row in self.client.get(timeline).json()], [0, 1, 1])
        for bad in [None, "abc", ["a", {}], []]:
            FraudAlert.objects.update(graph_ref={"event_ids": bad})
            self.assertEqual(self.client.get(timeline).json(), [])

    def test_migration(self):
        FraudAlert.objects.update(risk_score=None, features=[{"name": "fast_chain"}],
                                  participants=[{"client_id": "a", "role": "Участник"}], status="confirmed")
        migration = import_module("api.migrations.0003_alert_evidence")
        migration.populate(apps, connection.schema_editor())
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "confirmed")
        self.assertEqual(self.alert.risk_score, 0.75)
        self.assertEqual(self.alert.features[0]["weight"], 0.75)
        self.assertEqual(self.alert.participants[0]["role"], "initiator")

    def test_bad_filters(self):
        for query in ("limit=0", "limit=201", "offset=-1", "scheme=bad", "min_risk=NaN", "limit=1&limit=2"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/api/alerts/?" + query).status_code, 400)
        self.assertEqual(self.client.get("/investigations/?risk_min=120").status_code, 400)
        self.assertEqual(self.client.get("/api/alerts/?limit=200&offset=0").status_code, 200)

    @patch("api.graph_views.read_graph")
    def test_only_referenced_transfers_are_highlighted(self, reader):
        reader.return_value = {
            "nodes": [{"id": key, "type": "account"} for key in ("a", "b")],
            "edges": [
                {"source": "a", "target": "b", "type": "transfer_to", "details": {"event_id": key}}
                for key in ("a", "unrelated")
            ],
            "truncated": False,
        }
        data = self.client.get("/api/graph/", {"alert_id": self.alert.alert_id}).json()
        self.assertEqual([edge["evidence"] for edge in data["edges"]], [True, False])

    @patch("api.graph_views.read_graph", side_effect=ServiceUnavailable("offline"))
    def test_decision_without_graph(self, reader):
        with self.assertLogs("api.graph_views", level="WARNING"):
            response = self.client.get("/api/graph/", {"alert_id": self.alert.alert_id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["nodes"], [])
        self.assertEqual(response.json()["edges"], [])
        self.assertTrue(response.json()["meta"]["unavailable"])
        result = self.client.post(self.card + "decision/", {"status": "rejected", "comment": "Проверено"}, follow=True)
        self.assertContains(result, "Проверено")
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "rejected")
        self.assertEqual(self.alert.decisions.get().analyst, self.user)
        self.assertContains(self.client.get("/investigations/?status=rejected"), self.alert.alert_id)

    @patch("celery.app.control.Inspect.registered", return_value=None)
    @patch("api.tasks.replay_events.apply_async")
    def test_worker_unavailable(self, enqueue, registered):
        self.assertContains(self.client.get("/analytics/"), 'id="replay"')
        response = self.client.post("/api/replay/", {
            "start_time": self.now.isoformat(), "end_time": (self.now + timedelta(hours=1)).isoformat(),
        })
        self.assertEqual(response.status_code, 503)
        self.assertEqual(ReplayRun.objects.get().status, "failed")
        enqueue.assert_not_called()
