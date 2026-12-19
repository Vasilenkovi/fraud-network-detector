(() => {
  const form = document.getElementById("replay");
  const button = form.querySelector("button");
  const output = form.querySelector("output");
  const groups = form.querySelector("ul");
  function suggestRange() {
    const now = Date.now();
    form.elements.start_time.value = new Date(now - 86400000).toISOString().slice(0, 16);
    form.elements.end_time.value = new Date(now + 60000).toISOString().slice(0, 16);
  }
  suggestRange();

  async function poll(id) {
    const url = form.dataset.status.replace("00000000-0000-0000-0000-000000000000", id);
    for (let attempt = 0; attempt < 120; attempt++) {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error();
      const task = await response.json();
      if (task.status === "failed") {
        output.value = "Ошибка повторного анализа.";
        return;
      }
      if (task.status === "completed") {
        const ids = task.result.found_groups || [];
        output.value = "Завершено · 100%. Найдено групп " + ids.length + ".";
        document.dispatchEvent(new Event("analysis-complete"));
        for (const key of ids) {
          const li = document.createElement("li");
          const link = document.createElement("a");
          link.href = form.dataset.cases + encodeURIComponent(key) + "/";
          link.textContent = key;
          li.append(link);
          groups.append(li);
        }
        return;
      }
      output.value = task.progress ? "Идёт анализ…" : "Задача в очереди…";
      await new Promise(resolve => setTimeout(resolve, 2000));
    }
    output.value = "Задача ещё не завершена. Статус можно проверить по ссылке.";
    const link = document.createElement("a");
    link.href = url;
    link.textContent = "Проверить статус";
    groups.append(link);
  }

  // Keep the suggested range current when the tab has been open for a while.
  let customRange = false;
  form.addEventListener("input", () => { customRange = true; });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    groups.replaceChildren();
    if (!customRange) suggestRange();
    const data = new FormData(form);
    if (data.get("start_time") >= data.get("end_time")) {
      output.value = "Конец периода должен быть позже начала.";
      return;
    }
    button.disabled = true;
    output.value = "Запуск…";
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { "X-CSRFToken": data.get("csrfmiddlewaretoken"), "Content-Type": "application/json" },
        body: JSON.stringify({ start_time: data.get("start_time") + "Z", end_time: data.get("end_time") + "Z" }),
      });
      if (response.status === 503) {
        output.value = "Очередь недоступна. Проверьте Redis и Celery.";
        return;
      }
      if (!response.ok) throw new Error();
      await poll((await response.json()).task_id);
    } catch {
      output.value = "Не удалось получить ответ. Проверьте соединение и авторизацию.";
    } finally {
      button.disabled = false;
    }
  });
})();
