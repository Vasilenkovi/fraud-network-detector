(async () => {
  const list = document.getElementById("timeline");
  const item = text => {
    const row = document.createElement("li");
    row.textContent = text;
    return row;
  };
  try {
    const response = await fetch(list.dataset.url, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error();
    const rows = await response.json();
    const fragment = document.createDocumentFragment();
    for (const [index, tx] of rows.entries()) {
      const row = item(tx.source_account + " → " + (tx.target_account ?? "—"));
      const link = document.createElement("a");
      link.href = list.dataset.registry + "?q=" + encodeURIComponent(tx.event_id);
      link.textContent = tx.event_id;
      const time = new Date(tx.timestamp).toLocaleString("ru-RU", { timeZone: "UTC" });
      row.prepend(link, document.createElement("br"));
      row.append(document.createElement("br"), time + " UTC · Сумма " + (tx.amount ?? "—"));
      if (index) row.append(" · Через " + tx.time_diff_seconds + " с");
      fragment.append(row);
    }
    list.replaceChildren(rows.length ? fragment : item("Связанных переводов нет."));
  } catch {
    list.replaceChildren(item("Не удалось загрузить переводы. Обновите страницу."));
  }
})();
