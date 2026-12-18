from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from neo4j.exceptions import ServiceUnavailable
from django.utils.dateparse import parse_datetime
from api.models import FraudAlert


class GraphContractTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="graph-analyst")
        self.alert = FraudAlert.objects.create(
            alert_id="AL-GRAPH", fingerprint="graph-reference", reason="Связи",
            scheme="shared_device", graph_ref={"client_ids": ["one", "two"]},
        )
        self.url = reverse("investigation-graph")
        self.snapshot = {
            "nodes": [
                {"id": f"client:{key}", "type": "client", "label": key, "risk_level": None}
                for key in ("one", "two", "three")
            ],
            "edges": [
                {"id": f"edge:{target}", "type": "used", "source": "client:one", "target": f"client:{target}",
                 "label": "Связь", "amount": None, "is_suspicious": None, "details": {}}
                for target in ("two", "three")
            ],
            "root": "client:one",
            "truncated": False,
        }

    def test_graph_requires_authentication(self):
        self.assertEqual(self.client.get(self.url, {"client_id": "one"}).status_code, 403)

    @patch("api.graph_views.read_graph")
    def test_invalid_queries_do_not_read_neo4j(self, reader):
        self.client.force_login(self.user)
        for query in (
            {}, {"alert_id": self.alert.alert_id, "client_id": "one"}, {"client_id": "one", "depth": 0},
            {"client_id": "one", "depth": 4}, {"alert_id": self.alert.alert_id, "depth": 2},
            {"client_id": "one", "start_time": "2026-03-03T11:00Z", "end_time": "2026-03-03T10:00Z"},
            {"client_id": "one", "max_branches": 51}, {"client_id": "one", "node_type": "unknown"},
            {"client_id": ["one", "two"]},
        ):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(self.url, query).status_code, 400)
        reader.assert_not_called()

    @patch("api.graph_views.read_graph")
    def test_alert_scope_and_visibility(self, reader):
        self.client.force_login(self.user)
        reader.return_value = self.snapshot
        response = self.client.get(self.url, {
            "alert_id": self.alert.alert_id, "node_type": "client", "edge_type": "transfer_to",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["edges"], [])
        self.assertEqual(len(response.json()["nodes"]), 3)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(reader.call_args.kwargs["alert"], self.alert)

    @patch("api.graph_views.read_graph")
    def test_branch_limit_and_default_depth(self, reader):
        self.client.force_login(self.user)
        reader.return_value = self.snapshot
        response = self.client.get(self.url, {"client_id": "one", "max_branches": 1})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["meta"]["root"], "client:one")
        self.assertEqual(data["meta"]["branches_available"], 2)
        self.assertEqual(data["meta"]["branches_shown"], 1)
        self.assertEqual({node["id"] for node in data["nodes"]}, {"client:one", "client:three"})
        self.assertEqual([edge["target"] for edge in data["edges"]], ["client:three"])
        self.assertEqual(reader.call_args.kwargs["depth"], 2)

    @patch("api.graph_views.read_graph")
    def test_missing_alert_returns_not_found(self, reader):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url, {"alert_id": "unknown"}).status_code, 404)
        reader.assert_not_called()

    @patch("api.graph_views.read_graph", side_effect=ServiceUnavailable("test only"))
    def test_neo4j_failure_returns_service_unavailable(self, reader):
        self.client.force_login(self.user)
        with self.assertLogs("api.graph_views", level="WARNING"):
            response = self.client.get(self.url, {"client_id": "one"})
        self.assertEqual(response.status_code, 503)
        self.assertNotContains(response, "test only", status_code=503)

    @patch("api.graph_views.read_graph")
    def test_unknown_client_returns_empty_graph(self, reader):
        self.client.force_login(self.user)

        reader.return_value = {
            "nodes": [],
            "edges": [],
            "root": None,
            "truncated": False,
        }

        response = self.client.get(
            self.url,
            {"client_id": "unknown"},
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(data["nodes"], [])
        self.assertEqual(data["edges"], [])
        self.assertIsNone(data["meta"]["root"])
        self.assertEqual(data["meta"]["branches_available"], 0)
        self.assertEqual(data["meta"]["branches_shown"], 0)

    @patch("api.graph_views.read_graph")
    def test_graph_response_matches_contract(self, reader):
        self.client.force_login(self.user)
        self.snapshot["truncated"] = True
        reader.return_value = self.snapshot

        response = self.client.get(
            self.url,
            {"client_id": "one"},
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(set(data), {"nodes", "edges", "meta"})

        for node in data["nodes"]:
            self.assertEqual(
                set(node),
                {"id", "label", "type", "risk_level"},
            )

        node_ids = {node["id"] for node in data["nodes"]}

        for edge in data["edges"]:
            self.assertEqual(set(edge), {
                "id", "source", "target", "type",
                "label", "amount", "is_suspicious",
                "details",
            })

            self.assertIn(edge["source"], node_ids)
            self.assertIn(edge["target"], node_ids)

        self.assertEqual(data["meta"]["limits"], {
            "nodes": 120,
            "edges": 240,
        })

        self.assertTrue(data["meta"]["truncated"])

    @patch("api.graph_views.read_graph")
    def test_depth_and_time_parameters(self, reader):
        self.client.force_login(self.user)
        reader.return_value = self.snapshot

        start = "2026-03-03T10:00:00Z"
        end = "2026-03-03T11:00:00Z"

        response = self.client.get(self.url, {
            "client_id": "one",
            "depth": 3,
            "start_time": start,
            "end_time": end,
        })

        self.assertEqual(response.status_code, 200)

        reader.assert_called_once_with(
            alert=None,
            client_id="one",
            depth=3,
            start_time=parse_datetime(start),
            end_time=parse_datetime(end),
        )