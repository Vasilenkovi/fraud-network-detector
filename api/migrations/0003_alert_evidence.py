from django.db import migrations

from events.scoring_v1 import WEIGHTS


def populate(apps, schema_editor):
    alias = schema_editor.connection.alias
    alerts = apps.get_model("api", "FraudAlert").objects.using(alias)
    events = apps.get_model("events", "EventLog").objects.using(alias)
    for alert in alerts.filter(scheme__in=list(WEIGHTS)).iterator(chunk_size=200):
        if alert.risk_score is None:
            alert.risk_score = WEIGHTS[alert.scheme]
        for feature in alert.features or []:
            if feature.get("name") == alert.scheme and feature.get("weight") is None:
                feature["weight"] = WEIGHTS[alert.scheme]
        roles = {}
        people = alert.participants or []
        if alert.scheme == "shared_device":
            roles = {person["client_id"]: "device_user" for person in people}
        else:
            ref = alert.graph_ref if isinstance(alert.graph_ref, dict) else {}
            ids = ref.get("event_ids")
            if isinstance(ids, list):
                senders = list(events.filter(
                    event_id__in=[key for key in ids if isinstance(key, str)], event_type="transfer",
                ).order_by("event_time", "seq").values_list("client_id", flat=True))
                if len(senders) == 3:
                    roles = {person["client_id"]: "recipient" for person in people}
                    roles.update(dict.fromkeys(senders[1:], "transit"))
                    roles[senders[0]] = "initiator"
        for person in people:
            if person.get("role") in (None, "", "Участник") and person["client_id"] in roles:
                person["role"] = roles[person["client_id"]]
        alert.save(using=alias, update_fields=["features", "participants", "risk_score"])


class Migration(migrations.Migration):
    dependencies = [("api", "0002_rulethreshold_and_more"), ("events", "0001_initial")]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
