from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from api.models import FraudAlert, FraudAlertDecision
from events.models import EventLog


class DashboardTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="analyst", password="test-password")
        self.alert = FraudAlert.objects.create(
            alert_id="AL-EXAMPLE", fingerprint="alert-example", scheme="fast_chain", reason="Быстрый транзит",
            risk_score=0.78, status=FraudAlert.Status.IN_REVIEW,
            participants=[{"client_id": "client-1", "role": "Участник"}],
            graph_ref={"account_ids": ["src", "dst"], "event_ids": ["evt-1"]},
        )
        self.other = FraudAlert.objects.create(
            alert_id="AL-OTHER", fingerprint="alert-other", scheme="shared_device", reason="Общее устройство",
        )
        self.transfer = self.event("evt-1", EventLog.EventTypes.TRANSACTION, 75.5)
        self.event("evt-2", EventLog.EventTypes.LOGIN, 1000)
        self.event("evt-3", EventLog.EventTypes.TRANSACTION, 125)
        self.detail = reverse("dashboard:investigation", args=[self.alert.alert_id])
        self.register = reverse("dashboard:transactions")
        self.export = reverse("dashboard:transaction_export")

    @staticmethod
    def event(event_id, event_type, amount):
        return EventLog.objects.create(
            event_id=event_id, event_type=event_type, event_time=timezone.now(), client_id="client-1",
            account_id="src", payload={"target_account_id": "dst", "amount": amount},
        )

    def test_login_redirect_and_logout(self):
        for url in ("/", self.detail, self.register, reverse("dashboard:analytics"), self.export):
            self.assertRedirects(self.client.get(url), f"/accounts/login/?next={url}")
        self.assertContains(self.client.get(reverse("login")), "Вход в систему")
        response = self.client.post(reverse("login"), {"username": "analyst", "password": "test-password"})
        self.assertRedirects(response, reverse("dashboard:home"))
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))

    def test_investigations_filter_and_real_api_url(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:investigations"), {"risk_min": 70, "q": "client-1"})
        self.assertContains(response, self.alert.alert_id)
        self.assertNotContains(response, self.other.alert_id)
        page = self.client.get(self.detail)
        self.assertContains(page, reverse("investigation-graph"))
        self.assertContains(page, 'data-alert-id="AL-EXAMPLE"')
        self.assertContains(page, "78<span>/100</span>", html=True)
        self.assertContains(self.client.get(reverse("dashboard:investigation", args=[self.other.alert_id])), "Не рассчитан")

    def test_decision_validation_csrf_and_audit(self):
        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.user)
        endpoint = reverse("dashboard:decision", args=[self.alert.alert_id])
        self.assertEqual(secured.post(endpoint, {"status": "confirmed"}).status_code, 403)
        secured.get(self.detail)
        token = secured.cookies["csrftoken"].value
        bad = secured.post(endpoint, {"status": "rejected", "csrfmiddlewaretoken": token})
        self.assertContains(bad, "Укажите причину отклонения.", status_code=400)
        self.assertFalse(FraudAlertDecision.objects.exists())
        response = secured.post(endpoint, {"status": "confirmed", "csrfmiddlewaretoken": token})
        self.assertRedirects(response, self.detail)
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, FraudAlert.Status.CONFIRMED)
        self.assertEqual(self.alert.decisions.get().analyst, self.user)

    def test_registry_filters_and_export_actual_transfer_events(self):
        self.client.force_login(self.user)
        registry = self.client.get(self.register)
        self.assertEqual([value for _, value in registry.context["stats"]], [2, 1, 1, 0])
        self.assertContains(registry, 'class="tx-details"')
        self.assertContains(registry, 'data-selectable')
        self.assertContains(registry, self.detail)
        self.assertNotContains(registry, "evt-2")
        response = self.client.get(self.register, {"amount_max": 90, "status": "in_review", "risk": "high"})
        self.assertEqual([value for _, value in response.context["stats"]], [1, 0, 1, 0])
        self.assertEqual([row["id"] for row in response.context["page_rows"]], ["evt-1"])
        response = self.client.get(self.register, {"amount_min": "100"})
        self.assertEqual([row["id"] for row in response.context["page_rows"]], ["evt-3"])
        response = self.client.get(self.export, {"risk": "high"})
        self.assertContains(response, "evt-1")
        self.assertNotContains(response, "evt-2")
        self.assertNotContains(response, "evt-3")

    def test_empty_registry_and_filtered_pagination(self):
        self.client.force_login(self.user)
        empty = self.client.get(self.register, {"q": "missing"})
        self.assertNotContains(empty, 'class="tx-details"')
        self.assertContains(empty, "Переводы не найдены.")
        for i in range(21):
            self.event(f"page-{i}", EventLog.EventTypes.TRANSACTION, 1)
        page = self.client.get(self.register, {"q": "page-"})
        self.assertContains(page, 'href="?q=page-&amp;page=2"')
        self.assertContains(page, "1–20 из 21")

    def test_transaction_detail_excludes_non_transfers_and_links_case(self):
        self.client.force_login(self.user)
        view = reverse("dashboard:transaction_detail", args=[self.transfer.seq])
        self.assertContains(self.client.get(view), self.alert.alert_id)
        other = EventLog.objects.get(event_id="evt-2")
        self.assertEqual(self.client.get(reverse("dashboard:transaction_detail", args=[other.seq])).status_code, 404)

    def test_analytics_uses_dates_and_observed_decisions(self):
        self.client.force_login(self.user)
        FraudAlertDecision.objects.create(alert=self.alert, analyst=self.user, status=FraudAlert.Status.CONFIRMED)
        today = timezone.localdate()
        endpoint = reverse("dashboard:analytics")
        data = self.client.get(endpoint, {"start": today, "end": today}).context["series"]
        self.assertEqual(data["flow"], [2])
        self.assertEqual(data["confirmed"], [1])
        self.assertEqual(data["open"], [2])
        response = self.client.get(endpoint, {"start": today - timedelta(days=95), "end": today})
        self.assertContains(response, "от 1 до 90 дней")
