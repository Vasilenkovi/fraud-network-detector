(() => {
  const panel = document.querySelector("#case-graph");
  if (!panel) return;
  const canvas = document.querySelector("#graph-canvas");
  const form = document.querySelector("#graph-filters");
  const summary = document.querySelector("#graph-state");
  const zoomLevel = document.querySelector("#zoom-level");
  const nodeList = document.querySelector("#graph-node-list");
  const nodeFields = document.querySelector("#node-fields");
  const nodePlaceholder = document.querySelector("#node-placeholder");
  const details = {
    type: document.querySelector("#node-type"),
    id: document.querySelector("#node-id"),
    degree: document.querySelector("#node-degree"),
    neighbors: document.querySelector("#node-neighbors"),
  };
  if (typeof window.cytoscape !== "function") {
    summary.textContent = "Не удалось загрузить Cytoscape.js. Обновите страницу.";
    return;
  }

  const labels = Object.fromEntries([...form.querySelectorAll("input[type=checkbox]")].map(input => [
    input.value, input.parentElement.textContent.trim(),
  ]));
  const graphControls = ["zoom-out", "zoom-in", "fit-graph"].map(id => document.getElementById(id));
  graphControls.forEach(control => { control.disabled = true; });
  const cy = window.cytoscape({
    container: canvas,
    elements: [],
    minZoom: 0.18,
    maxZoom: 3,
    selectionType: "single",
    style: [
      { selector: "node", style: {
        label: "data(shortLabel)", width: 34, height: 34, "font-size": 10,
        "color": "#30323a", "text-valign": "bottom", "text-margin-y": 6,
        "border-color": "#34363d", "border-width": 1.5, "background-color": "#d8dce2",
        "text-background-color": "#f8f9fa", "text-background-opacity": 0.94, "text-background-padding": 2,
      } },
      { selector: 'node[type = "client"]', style: { "background-color": "#ffdd2d", shape: "ellipse" } },
      { selector: 'node[type = "account"]', style: { "background-color": "#b6c8ea", shape: "round-rectangle" } },
      { selector: 'node[type = "device"]', style: { "background-color": "#b7d3c4", shape: "diamond" } },
      { selector: "node.root-node", style: { "border-width": 3, width: 40, height: 40 } },
      { selector: "node:selected", style: { "border-width": 4, "border-color": "#154a9c" } },
      { selector: "edge", style: {
        width: 1.5, "line-color": "#79828e", "target-arrow-color": "#505e70",
        "curve-style": "bezier",
      } },
      { selector: 'edge[type = "used"]', style: { "line-style": "dashed" } },
      { selector: 'edge[type = "transfer_to"]', style: { width: 2, "target-arrow-shape": "triangle" } },
      { selector: 'edge.evidence', style: {
        "line-color": "#af3b22", "target-arrow-color": "#af3b22", width: 4,
      } },
    ],
  });
  const positions = new Map();
  let selected = null;
  let pending = null;
  let appliedLimit = null;

  function zoomChanged() {
    zoomLevel.value = Math.round(cy.zoom() * 100) + "%";
  }

  function adjustZoom(factor) {
    cy.zoom({
      level: Math.min(cy.maxZoom(), Math.max(cy.minZoom(), cy.zoom() * factor)),
      renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 },
    });
  }

  function showNode(node) {
    selected = node ? node.id() : null;
    nodePlaceholder.hidden = Boolean(node);
    nodeFields.hidden = !node;
    if (!node) return;
    details.type.textContent = labels[node.data("type")];
    details.id.textContent = node.data("label");
    details.degree.textContent = "(" + node.connectedEdges().length + ")";
    details.neighbors.replaceChildren();
    node.connectedEdges().forEach(edge => {
      const other = edge.source().id() === node.id() ? edge.target() : edge.source();
      const parts = [labels[edge.data("type")], other.data("label")];
      const edgeDetails = edge.data("details");
      if (edgeDetails.amount != null) parts.push(edgeDetails.amount);
      const moment = edgeDetails.event_time || edgeDetails.last_seen;
      if (moment) parts.push(moment);
      const entry = document.createElement("li");
      const neighbor = document.createElement("button");
      neighbor.type = "button";
      neighbor.className = "text-button";
      neighbor.textContent = parts.join(" · ");
      neighbor.addEventListener("click", () => selectNode(other, true));
      entry.append(neighbor);
      details.neighbors.append(entry);
    });
  }

  function selectNode(node, panToNode = false) {
    cy.$(":selected").unselect();
    node.select();
    if (panToNode) cy.center(node);
    showNode(node);
  }

  function draw(data, reset) {
    const preserveCamera = !reset && cy.nodes().length > 0;
    const camera = { zoom: cy.zoom(), pan: { ...cy.pan() } };
    if (reset) {
      positions.clear();
      selected = null;
    } else {
      cy.nodes().forEach(node => positions.set(node.id(), { ...node.position() }));
    }

    const elements = data.nodes.map(node => ({
      group: "nodes",
      classes: node.id === data.meta.root ? "root-node" : "",
      data: { ...node, shortLabel: node.label.length > 17 ? node.label.slice(0, 8) + "…" + node.label.slice(-4) : node.label },
    })).concat(data.edges.map(edge => ({ group: "edges", data: edge, classes: edge.evidence ? "evidence" : "" })));
    cy.batch(() => {
      cy.elements().remove();
      cy.add(elements);
    });
    nodeList.replaceChildren();
    const available = cy.nodes().length > 0;
    graphControls.forEach(control => { control.disabled = !available; });

    if (available) {
      const root = data.meta.root ? cy.getElementById(data.meta.root) : undefined;
      cy.layout({ name: "breadthfirst", roots: root, directed: false, spacingFactor: 1.35, fit: false }).run();
      cy.nodes().forEach(node => {
        if (positions.has(node.id())) node.position(positions.get(node.id()));
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.className = "text-button";
        button.type = "button";
        button.textContent = labels[node.data("type")] + " · " + node.data("label");
        button.addEventListener("click", () => selectNode(node, true));
        item.append(button);
        nodeList.append(item);
      });
      if (preserveCamera) cy.viewport(camera);
      else cy.fit(cy.elements(), 48);
    }

    const old = selected ? cy.getElementById(selected) : null;
    if (old && old.length) selectNode(old);
    else showNode(null);
    const messages = available ? ["Вершины: " + data.nodes.length, "Связи: " + data.edges.length] : ["По заданным условиям граф пуст."];
    if (available && data.meta.max_branches !== null) {
      messages.push("Ветки: " + data.meta.branches_shown + " из " + data.meta.branches_available);
    }
    if (data.meta.truncated) messages.push("Граф сокращён серверным лимитом.");
    summary.textContent = data.meta.unavailable
      ? "Граф временно недоступен. Карточка и решение доступны."
      : messages.join(" · ");
  }

  async function loadGraph(limit, reset = false) {
    const params = new URLSearchParams({ alert_id: panel.dataset.alertId });
    for (const kind of ["node_type", "edge_type"]) {
      const inputs = [...form.querySelectorAll('[name="' + kind + '"]')];
      const checked = inputs.filter(input => input.checked);
      if (!checked.length) {
        summary.textContent = "Выберите хотя бы один тип в каждом разделе видимости.";
        return;
      }
      if (checked.length < inputs.length) checked.forEach(input => params.append(kind, input.value));
    }
    if (limit !== null) params.set("max_branches", String(limit));
    if (pending) pending.abort();
    const controller = new AbortController();
    pending = controller;
    const url = new URL(panel.dataset.url, window.location.href);
    url.search = params;
    summary.textContent = "Загрузка графа…";
    canvas.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(url, {
        credentials: "same-origin", signal: controller.signal, headers: { Accept: "application/json" },
      });
      if (response.status === 401 || response.status === 403) {
        window.location.assign(panel.dataset.login);
        return;
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Проверьте параметры графа.");
      if (pending !== controller) return;
      draw(data, reset);
      appliedLimit = limit;
    } catch (error) {
      if (error.name !== "AbortError" && pending === controller) {
        summary.textContent = "Ошибка загрузки. " + (error.message || "Попробуйте ещё раз.");
      }
    } finally {
      if (pending === controller) {
        pending = null;
        canvas.removeAttribute("aria-busy");
      }
    }
  }

  const hint = document.getElementById("node-hint");
  cy.on("mouseover", "node", ({ target }) => {
    hint.textContent = labels[target.data("type")] + " · " + target.data("label");
    hint.hidden = false;
  });
  cy.on("mouseout grab remove", "node", () => { hint.hidden = true; });
  cy.on("zoom", zoomChanged);
  cy.on("tap", "node", event => selectNode(event.target));
  cy.on("tap", event => {
    if (event.target === cy) {
      cy.$(":selected").unselect();
      showNode(null);
    }
  });
  document.querySelector("#zoom-out").addEventListener("click", () => adjustZoom(1 / 1.25));
  document.querySelector("#zoom-in").addEventListener("click", () => adjustZoom(1.25));
  document.querySelector("#fit-graph").addEventListener("click", () => cy.fit(cy.elements(), 48));
  form.addEventListener("submit", event => {
    event.preventDefault();
    loadGraph(Number(form.elements.max_branches.value));
  });
  document.querySelector("#apply-visibility").addEventListener("click", () => {
    form.querySelector(".graph-filter").open = false;
    loadGraph(appliedLimit);
  });
  document.querySelector("#reset-graph").addEventListener("click", () => {
    form.reset();
    form.querySelector(".graph-filter").open = false;
    loadGraph(null, true);
  });
  if (window.ResizeObserver) new ResizeObserver(() => cy.resize()).observe(canvas);
  loadGraph(null, true);
})();
