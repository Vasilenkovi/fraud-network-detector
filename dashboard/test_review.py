from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone

from api.models import FraudAlert
from api.services import expire_reviews


class ReviewTests(TestCase):
    def setUp(self):
        self.alert = FraudAlert.objects.create(alert_id="AL-Q", fingerprint="q", scheme="fast_chain")
        self.a = get_user_model().objects.create_user("a")
        self.b = get_user_model().objects.create_user("b")
        self.client.force_login(self.a)
        self.card = "/investigations/AL-Q/"
        self.endpoint = "/api/alerts/AL-Q/decision/"

    def tab(self, token, action="claim"):
        return self.client.post(self.card + "review/", {"token": token, "action": action})

    def test_release_last_tab(self):
        one, two = uuid4(), uuid4()
        self.assertEqual(self.tab(one).status_code, 200)
        self.tab(two)
        self.tab(one, "release")
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "in_review")
        self.tab(two, "release")
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "new")

    def test_exclusive_and_final(self):
        token = uuid4()
        self.tab(token)
        self.client.force_login(self.b)
        self.assertEqual(self.tab(uuid4()).status_code, 409)
        for endpoint in [self.endpoint, self.card + "decision/"]:
            self.assertEqual(self.client.post(endpoint, {"status": "confirmed"}).status_code, 409)
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.endpoint, {"status": "confirmed"}).status_code, 200)
        self.tab(token, "release")
        self.assertEqual(self.client.post(self.endpoint, {"status":"rejected", "comment":"x"}).status_code, 409)
        self.assertEqual(self.alert.decisions.count(), 1)
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "confirmed")
        self.assertNotContains(self.client.get(self.card), 'id="review-form"')

    def test_expiry(self):
        self.tab(uuid4())
        self.alert.review_tabs.update(expires=timezone.now())
        expire_reviews()
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "new")

    @patch("api.inject.Producer")
    def test_analyst_permission(self, producer):
        self.assertNotContains(self.client.get("/analytics/"), 'id="inject"')
        self.a.user_permissions.add(Permission.objects.get(codename="inject_scenario"))
        self.assertContains(self.client.get("/analytics/"), 'id="inject"')
        producer.return_value.flush.return_value = 0
        self.assertEqual(self.client.post("/api/generator/inject/", {"scheme_type":"cycle"}).status_code, 202)
