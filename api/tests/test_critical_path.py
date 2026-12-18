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

from django.test import Client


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

    @patch("api.graph_views.read_graph")
    def test_successful_critical_user_path(self, reader):
        self.user.set_password("test-password")
        self.user.save(update_fields=["password"])

        client = Client(enforce_csrf_checks=True)

        client.get("/accounts/login/")

        response = client.post(
            "/accounts/login/",
            {
                "username": self.user.username,
                "password": "test-password",
                "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
            },
        )

        self.assertRedirects(response, "/")

        self.assertEqual(
            client.session["_auth_user_id"],
            str(self.user.pk),
        )

        response = client.get("/investigations/")

        self.assertContains(response, self.alert.alert_id)

        response = client.get("/api/alerts/", {
            "status": "new",
            "scheme": "fast_chain",
            "min_risk": 0.7,
            "limit": 10,
            "offset": 0,
        })

        self.assertEqual(response.status_code, 200)

        rows = response.json()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], self.alert.alert_id)

        self.assertEqual(set(rows[0]), {
            "id",
            "risk_score",
            "status",
            "reason",
            "created_at",
        })

        card = client.get(self.card)

        self.assertContains(card, "/api/graph/")
        self.assertContains(card, self.api + "transactions/")

        response = client.get(self.api)

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(data["id"], self.alert.alert_id)
        self.assertEqual(data["status"], "new")
        self.assertEqual(data["risk_score"], 0.75)
        self.assertTrue(data["features"])
        self.assertEqual(len(data["participants"]), 4)

        reader.return_value = {
            "nodes": [
                {
                    "id": f"account:{key}",
                    "label": key,
                    "type": "account",
                    "risk_level": None,
                }
                for key in "abcd"
            ],
            "edges": [
                {
                    "id": f"transfer:{source}",
                    "source": f"account:{source}",
                    "target": f"account:{target}",
                    "type": "transfer_to",
                    "label": "Перевод",
                    "amount": 100,
                    "is_suspicious": None,
                    "details": {"event_id": source},
                }
                for source, target in [
                    ("a", "b"),
                    ("b", "c"),
                    ("c", "d"),
                ]
            ],
            "root": "account:a",
            "truncated": False,
        }

        response = client.get(
            "/api/graph/",
            {"alert_id": self.alert.alert_id},
        )

        self.assertEqual(response.status_code, 200)

        graph = response.json()

        self.assertEqual(len(graph["nodes"]), 4)
        self.assertEqual(len(graph["edges"]), 3)

        self.assertTrue(
            all(edge["evidence"] for edge in graph["edges"])
        )

        response = client.get(
            self.api + "transactions/"
        )

        self.assertEqual(response.status_code, 200)

        transactions = response.json()

        self.assertEqual(
            [row["event_id"] for row in transactions],
            ["a", "b", "c"],
        )

        self.assertEqual(
            [row["time_diff_seconds"] for row in transactions],
            [0, 1, 1],
        )

        decision_data = {
            "status": "confirmed",
            "comment": "Подозрительная цепочка подтверждена",
        }

        before = timezone.now()

        response = client.post(
            self.api + "decision/",
            decision_data,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "success")

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.CONFIRMED,
        )

        decision = self.alert.decisions.get()

        self.assertEqual(decision.analyst, self.user)
        self.assertEqual(decision.status, "confirmed")
        self.assertEqual(
            decision.comment,
            decision_data["comment"],
        )

        self.assertGreaterEqual(decision.created_at, before)
        self.assertLessEqual(decision.created_at, timezone.now())

        card = client.get(self.card)

        self.assertEqual(
            card.context["alert"].status,
            FraudAlert.Status.CONFIRMED,
        )

        self.assertContains(card, decision.comment)
        self.assertIn(decision, list(card.context["decisions"]))

        response = client.get(
            "/api/alerts/?status=confirmed"
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            [item["id"] for item in response.json()],
            [self.alert.alert_id],
        )

        response = client.get(
            "/investigations/?status=confirmed"
        )

        self.assertContains(response, self.alert.alert_id)

        response = client.get(
            "/api/alerts/?status=new"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_rejection_critical_user_path(self):
        response = self.client.get("/investigations/")

        self.assertContains(response, self.alert.alert_id)

        response = self.client.get(self.card)

        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            self.api + "decision/",
            {"status": "rejected"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("comment", response.json())

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.NEW,
        )

        self.assertFalse(self.alert.decisions.exists())

        comment = "Группа не является мошеннической"

        response = self.client.post(
            self.card + "decision/",
            {
                "status": "rejected",
                "comment": comment,
            },
        )

        self.assertRedirects(response, self.card)

        self.alert.refresh_from_db()

        self.assertEqual(
            self.alert.status,
            FraudAlert.Status.REJECTED,
        )

        decision = self.alert.decisions.get()

        self.assertEqual(decision.analyst, self.user)
        self.assertEqual(decision.status, "rejected")
        self.assertEqual(decision.comment, comment)
        self.assertIsNotNone(decision.created_at)

        response = self.client.get(self.api)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "rejected")

        card = self.client.get(self.card)

        self.assertContains(card, comment)
        self.assertIn(decision, list(card.context["decisions"]))

        response = self.client.get(
            "/investigations/?status=rejected"
        )

        self.assertContains(response, self.alert.alert_id)