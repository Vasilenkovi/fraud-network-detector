function renderAnalytics() {
  const source = document.querySelector("#analytics-series");
  if (!source) return;
  const data = JSON.parse(source.textContent);
  const namespace = "http://www.w3.org/2000/svg";
  const formatter = new Intl.DateTimeFormat("ru", { day: "numeric", month: "short", timeZone: "UTC" });
  const formatDay = day => formatter.format(new Date(day + "T00:00:00Z"));

  function svgElement(tag, attributes = {}) {
    const item = document.createElementNS(namespace, tag);
    for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
    return item;
  }

  function lineChart(container, series) {
    const width = 560;
    const height = 220;
    const left = 44;
    const right = 18;
    const top = 14;
    const bottom = 36;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const max = Math.max(1, ...series.flatMap(line => line.values));
    const steps = max < 4 ? max : 4;
    const interval = Math.ceil(max / steps);
    const peak = interval * steps;
    const x = index => data.days.length === 1 ? left + plotWidth / 2 : left + plotWidth * index / (data.days.length - 1);
    const y = value => height - bottom - plotHeight * value / peak;
    const svg = svgElement("svg", { viewBox: "0 0 " + width + " " + height, "aria-hidden": "true" });

    for (let value = 0; value <= peak; value += interval) {
      svg.append(svgElement("line", { x1: left, y1: y(value), x2: width - right, y2: y(value), class: "grid-line" }));
      const label = svgElement("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" });
      label.textContent = String(value);
      svg.append(label);
    }
    const labelCount = Math.min(5, data.days.length);
    for (let tick = 0; tick < labelCount; tick += 1) {
      const index = labelCount === 1 ? 0 : Math.round(tick * (data.days.length - 1) / (labelCount - 1));
      const label = svgElement("text", { x: x(index), y: height - 12, "text-anchor": tick === 0 && labelCount > 1 ? "start" : tick === labelCount - 1 && labelCount > 1 ? "end" : "middle" });
      label.textContent = formatDay(data.days[index]);
      svg.append(label);
    }
    for (const line of series) {
      const path = svgElement("polyline", {
        points: line.values.map((value, i) => x(i) + "," + y(value)).join(" "),
        class: line.style,
      });
      svg.append(path);
      if (line.values.length === 1) {
        svg.append(svgElement("circle", { cx: x(0), cy: y(line.values[0]), r: 4, class: line.style }));
      }
    }
    container.append(svg);

    const disclosure = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Значения по дням";
    const list = document.createElement("ul");
    list.className = "plain-list daily-values";
    data.days.forEach((day, index) => {
      const entry = document.createElement("li");
      entry.textContent = [formatDay(day), ...series.map(line => line.label + ": " + line.values[index])].join(" · ");
      list.append(entry);
    });
    disclosure.append(summary, list);
    container.append(disclosure);
  }

  lineChart(document.querySelector("#chart-flow"), [{ label: "Переводы", style: "flow-line", values: data.flow }]);
  lineChart(document.querySelector("#chart-dynamics"), [
    { label: "Подтверждения", style: "confirm", values: data.confirmed },
    { label: "Отклонения", style: "reject", values: data.rejected },
    { label: "Открытые группы", style: "active", values: data.open },
  ]);
  const risks = [...document.querySelectorAll(".risk-list [data-count]")];
  const total = risks.reduce((sum, item) => sum + Number(item.dataset.count), 0);
  document.querySelector(".donut__total").textContent = total;
  if (total) {
    let angle = 0;
    const segments = risks.map(item => {
      const color = getComputedStyle(item.querySelector(".risk-dot")).backgroundColor;
      const start = angle;
      angle += Number(item.dataset.count) / total * 360;
      return `${color} ${start}deg ${angle}deg`;
    });
    document.querySelector(".donut__chart").style.background = `conic-gradient(${segments.join(",")})`;
  }
  document.querySelectorAll(".bars").forEach(list => {
    const bars = [...list.querySelectorAll("[data-count]")];
    const max = Math.max(1, ...bars.map(item => Number(item.dataset.count)));
    bars.forEach(item => {
      item.querySelector(".bar-track > div").style.width = Number(item.dataset.count) / max * 100 + "%";
    });
  });
}

(() => {
  const report = document.getElementById("analytics-report");
  if (!report) return;
  const status = document.getElementById("refresh-status");
  let previous = report.innerHTML;
  renderAnalytics();
  let pending;
  async function refresh() {
    pending?.abort();
    const request = pending = new AbortController();
    try {
      const response = await fetch(location.href, { cache: "no-store", signal: request.signal });
      if (!response.ok || response.redirected) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = page.getElementById("analytics-report");
      if (!next) throw new Error();
      const markup = next.innerHTML;
      if (markup !== previous) {
        const opened = [...report.querySelectorAll("details")].map(item => item.open);
        report.replaceChildren(...next.childNodes);
        renderAnalytics();
        report.querySelectorAll("details").forEach((item, i) => { item.open = opened[i]; });
        previous = markup;
      }
      status.textContent = "Отчёт обновлён в " + new Date().toLocaleTimeString("ru") + " · каждые 15 секунд";
    } catch (error) {
      if (!request.signal.aborted) status.textContent = "Не удалось обновить отчёт. Повтор через 15 секунд.";
    }
  }
  setInterval(() => { if (!document.hidden) refresh(); }, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  document.addEventListener("analysis-complete", refresh);
})();
