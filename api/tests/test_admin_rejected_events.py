from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from events.models import RejectedEvent
from datetime import timedelta
from django.utils import timezone
from django.utils.dateparse import parse_datetime


class EndpointTests(APITestCase):
    url = "/api/admin/rejected-events/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", is_staff=True)
        self.client.force_authenticate(self.user)

    def test_access(self):
        self.client.force_authenticate(None)
        method = "get"
        self.assertIn(getattr(self.client, method)(self.url).status_code, (401, 403))
        self.user.is_staff = False
        self.client.force_authenticate(self.user)
        self.assertEqual(getattr(self.client, method)(self.url).status_code, 403)


    def test_log(self):
        self.assertEqual(self.client.get(self.url).json(), [])
        RejectedEvent.objects.create(raw="bad", reason="invalid", partition=0, offset=1, topic="events")
        row, = self.client.get(self.url).json()
        self.assertEqual(set(row), {"raw", "reason", "timestamp"})
        self.assertEqual(row["raw"], "bad")

    def test_log_order_and_fields(self):
        now = timezone.now()

        first = RejectedEvent.objects.create(
            raw="first event",
            reason="invalid timestamp",
            partition=0,
            offset=1,
            topic="events",
        )

        second = RejectedEvent.objects.create(
            raw="second event",
            reason="invalid schema",
            partition=0,
            offset=2,
            topic="events",
        )

        third = RejectedEvent.objects.create(
            raw="third event",
            reason="missing field",
            partition=0,
            offset=3,
            topic="events",
        )

        RejectedEvent.objects.filter(pk=first.pk).update(
            received_at=now
        )

        RejectedEvent.objects.filter(pk=second.pk).update(
            received_at=now - timedelta(hours=1)
        )

        RejectedEvent.objects.filter(pk=third.pk).update(
            received_at=now
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        rows = response.json()

        self.assertEqual(
            [row["raw"] for row in rows],
            ["third event", "first event", "second event"],
        )

        self.assertEqual(
            [row["reason"] for row in rows],
            ["missing field", "invalid timestamp", "invalid schema"],
        )

        self.assertEqual(parse_datetime(rows[0]["timestamp"]), now)
        self.assertEqual(parse_datetime(rows[1]["timestamp"]), now)
        self.assertEqual(
            parse_datetime(rows[2]["timestamp"]),
            now - timedelta(hours=1),
        )

    def test_log_is_read_only(self):
        response = self.client.post(
            self.url,
            {
                "raw": "example",
                "reason": "example error",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 405)
        self.assertFalse(RejectedEvent.objects.exists())