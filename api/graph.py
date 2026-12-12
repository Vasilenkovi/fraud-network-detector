from collections import defaultdict, deque

from django import forms

from events.graph_reader import EDGE_TYPES, MAX_EDGES, MAX_NODES, NODE_TYPES

MAX_BRANCHES = 50
DEFAULT_BRANCHES = 10
MAX_DEPTH = 3


class GraphOptions(forms.Form):
    alert_id = forms.CharField(required=False, max_length=64)
    client_id = forms.CharField(required=False, max_length=64)
    depth = forms.IntegerField(required=False, min_value=1, max_value=MAX_DEPTH)
    start_time = forms.DateTimeField(required=False)
    end_time = forms.DateTimeField(required=False)
    max_branches = forms.IntegerField(required=False, min_value=1, max_value=MAX_BRANCHES)
    node_type = forms.MultipleChoiceField(required=False, choices=NODE_TYPES.items())
    edge_type = forms.MultipleChoiceField(required=False, choices=EDGE_TYPES.items())

    def clean(self):
        data = super().clean()
        if set(self.data) - set(self.fields):
            self.add_error(None, "Неизвестный параметр графа.")
        for name, field in self.fields.items():
            values = self.data.getlist(name)
            if isinstance(field, forms.MultipleChoiceField):
                if len(values) != len(set(values)):
                    self.add_error(name, "Параметр содержит повторяющиеся значения.")
            elif len(values) > 1:
                self.add_error(name, "Укажите одно значение.")
        if bool(data.get("alert_id")) == bool(data.get("client_id")):
            self.add_error(None, "Укажите ровно один параметр alert_id или client_id.")
        if data.get("alert_id") and data.get("depth") is not None:
            self.add_error("depth", "Глубина применяется при запросе по client_id.")
        start, end = data.get("start_time"), data.get("end_time")
        if start is not None and end is not None and end < start:
            self.add_error("end_time", "Конец периода должен быть не раньше начала.")
        return data


def _branches(root, nodes, edges, limit):
    neighbors = defaultdict(set)
    for edge in edges:
        source, target = edge["source"], edge["target"]
        if source != target:
            neighbors[source].add(target)
            neighbors[target].add(source)

    first_hop = sorted(neighbors[root])
    if limit is None:
        return set(nodes), len(first_hop), len(first_hop)

    # In a cycle, a vertex belongs to the first shortest branch that reaches it.
    branch_of = {root: None}
    branch_of.update((node, node) for node in first_hop)
    pending = deque(first_hop)
    while pending:
        parent = pending.popleft()
        for node in sorted(neighbors[parent]):
            if node not in branch_of:
                branch_of[node] = branch_of[parent]
                pending.append(node)

    chosen = set(first_hop[:limit])
    visible = {node for node, branch in branch_of.items() if branch in chosen}
    return visible | {root}, len(first_hop), len(chosen)


def graph_response(snapshot, scheme, options):
    node_types = options["node_type"] or NODE_TYPES
    edge_types = options["edge_type"] or EDGE_TYPES
    nodes = {
        node["id"]: node for node in snapshot["nodes"] if node["type"] in node_types
    }
    edges = [
        edge for edge in snapshot["edges"]
        if edge["type"] in edge_types and edge["source"] in nodes and edge["target"] in nodes
    ]
    preferred = ("device", "client", "account") if scheme == "shared_device" else ("account", "client", "device")
    degree = defaultdict(set)
    for edge in edges:
        a, b = edge["source"], edge["target"]
        if a != b:
            degree[a].add(b)
            degree[b].add(a)
    root = snapshot.get("root")
    if root not in nodes:
        root = min(
            nodes, key=lambda key: (not degree[key], preferred.index(nodes[key]["type"]), -len(degree[key]), key),
            default=None,
        )
    visible, total, shown = _branches(root, nodes, edges, options["max_branches"]) if root else (set(), 0, 0)
    return {
        "nodes": [node for key, node in nodes.items() if key in visible],
        "edges": [edge for edge in edges if edge["source"] in visible and edge["target"] in visible],
        "meta": {
            "root": root,
            "max_branches": options["max_branches"],
            "branches_available": total,
            "branches_shown": shown,
            "truncated": snapshot["truncated"],
            "limits": {"nodes": MAX_NODES, "edges": MAX_EDGES},
        },
    }
