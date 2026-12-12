import math

from django.utils import timezone

from .neo4j_client import Neo4jGraphClient

NODE_KEYS = {"Client": "client_id", "Account": "account_id", "Device": "device_id"}
NODE_TYPES = {"client": "Клиент", "account": "Счёт", "device": "Устройство"}
EDGE_TYPES = {
    "owner_of": "Владеет счётом",
    "used": "Использовал устройство",
    "transfer_to": "Перевод",
}
MAX_IDS_PER_TYPE = 40
MAX_EVENT_IDS = 1000
MAX_NODES = 120
MAX_EDGES = 240

RELATIONSHIPS = "OWNER_OF|USED|TRANSFER_TO"
PERIOD = """
    ($start_time IS NULL AND $end_time IS NULL OR coalesce(r.event_time, r.last_seen) IS NULL OR
      (($start_time IS NULL OR coalesce(r.event_time, r.last_seen) >= datetime($start_time)) AND
       ($end_time IS NULL OR coalesce(r.event_time, r.last_seen) <= datetime($end_time))))
"""

ALERT_NODES = """
CALL () {
    MATCH (n:Client) WHERE n.client_id IN $client_ids RETURN n
    UNION ALL
    MATCH (n:Account) WHERE n.account_id IN $account_ids RETURN n
    UNION ALL
    MATCH (n:Device) WHERE n.device_id IN $device_ids RETURN n
}
RETURN n
"""

NEIGHBORS = f"""
UNWIND $frontier AS id
MATCH (a) WHERE elementId(a) = id
MATCH (a)-[r:{RELATIONSHIPS}]-(n)
WHERE (n:Client OR n:Account OR n:Device)
  AND NOT elementId(n) IN $visited AND {PERIOD}
RETURN DISTINCT n
ORDER BY elementId(n)
LIMIT $limit
"""

EDGES = f"""
UNWIND $nodes AS id
MATCH (a) WHERE elementId(a) = id
MATCH (a)-[r:{RELATIONSHIPS}]->(b)
WHERE elementId(b) IN $nodes
  AND (type(r) <> 'TRANSFER_TO' OR $event_ids IS NULL OR r.event_id IN $event_ids)
  AND {PERIOD}
RETURN r
ORDER BY CASE type(r) WHEN 'TRANSFER_TO' THEN 0 WHEN 'USED' THEN 1 ELSE 2 END,
         elementId(r)
LIMIT $limit
"""


def _number(value):
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    return None


def _node_data(node):
    for label, field in NODE_KEYS.items():
        key = node.get(field)
        if label in node.labels and isinstance(key, str) and key:
            risk = _number(node.get("risk_level"))
            return {
                "id": f"{label.lower()}:{key}",
                "type": label.lower(),
                "label": key,
                "risk_level": risk if risk is not None and 0 <= risk <= 100 else None,
            }
    return None


def _edge_data(rel, source, target):
    kind = rel.type.lower()
    amount = _number(rel.get("amount"))
    suspicious = rel.get("is_suspicious")
    details = {
        key: str(rel[key])
        for key in ("event_id", "event_time", "last_seen")
        if rel.get(key) is not None
    }
    if amount is not None:
        details["amount"] = amount
    return {
        "id": f"edge:{rel.element_id}",
        "source": source,
        "target": target,
        "type": kind,
        "label": EDGE_TYPES[kind],
        "amount": amount,
        "is_suspicious": suspicious if isinstance(suspicious, bool) else None,
        "details": details,
    }


def _alert_reference(reference):
    params = {}
    truncated = False
    for field in ("client_ids", "account_ids", "device_ids", "event_ids"):
        values = reference.get(field, []) if isinstance(reference, dict) else []
        if not isinstance(values, list):
            values = []
        ids = dict.fromkeys(value for value in values if isinstance(value, str) and 0 < len(value) <= 64)
        max_ids = MAX_EVENT_IDS if field == "event_ids" else MAX_IDS_PER_TYPE
        params[field] = list(ids)[:max_ids]
        truncated |= len(ids) > max_ids
    return params, truncated


def _client_nodes(tx, client_id, depth, dates):
    root_record = tx.run("MATCH (n:Client {client_id: $id}) RETURN n", id=client_id).single()
    if root_record is None:
        return [], None, False
    root = root_record["n"]
    nodes = [root]
    frontier = [root.element_id]
    truncated = False
    for _ in range(depth):
        remaining = MAX_NODES - len(nodes)
        neighbors = [
            record["n"]
            for record in tx.run(
                NEIGHBORS, frontier=frontier, visited=[node.element_id for node in nodes],
                limit=remaining + 1, **dates,
            )
        ]
        nodes.extend(neighbors[:remaining])
        if len(neighbors) > remaining:
            truncated = True
            break
        if not neighbors:
            break
        frontier = [node.element_id for node in neighbors]
    return nodes, root, truncated


def _date_parameter(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        value = timezone.make_aware(value)
    return value.isoformat()


def read_graph(*, alert=None, client_id=None, depth=2, start_time=None, end_time=None):
    """Read an alert's known participants or a bounded neighborhood around a client."""
    dates = {"start_time": _date_parameter(start_time), "end_time": _date_parameter(end_time)}
    reference, truncated = _alert_reference(alert.graph_ref) if alert else ({}, False)
    snapshot = {"nodes": [], "edges": [], "truncated": truncated, "root": None}
    if alert and not any(reference[key] for key in ("client_ids", "account_ids", "device_ids")):
        return snapshot

    client = Neo4jGraphClient(initialize_constraints=False)
    try:
        with client.driver.session(default_access_mode="READ") as session:
            with session.begin_transaction(timeout=5) as tx:
                if alert:
                    nodes = [record["n"] for record in tx.run(ALERT_NODES, **reference)]
                    root = None
                else:
                    nodes, root, snapshot["truncated"] = _client_nodes(tx, client_id, depth, dates)
                mapped = {node.element_id: data for node in nodes if (data := _node_data(node))}
                snapshot["nodes"] = sorted(mapped.values(), key=lambda node: node["id"])
                if root:
                    snapshot["root"] = mapped[root.element_id]["id"]
                if not mapped:
                    return snapshot

                rels = [
                    record["r"] for record in tx.run(
                        EDGES, nodes=list(mapped), event_ids=reference.get("event_ids"),
                        limit=MAX_EDGES + 1, **dates,
                    )
                ]
                snapshot["truncated"] |= len(rels) > MAX_EDGES
                snapshot["edges"] = [
                    _edge_data(rel, mapped[rel.start_node.element_id]["id"], mapped[rel.end_node.element_id]["id"])
                    for rel in rels[:MAX_EDGES]
                ]
        return snapshot
    finally:
        client.close()
