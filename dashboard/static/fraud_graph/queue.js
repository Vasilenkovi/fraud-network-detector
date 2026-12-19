(() => {
  let pending = false;
  const notice = document.getElementById("queue-notice");
  async function refresh() {
    if (pending || document.hidden) return;
    pending = true;
    try {
      const response = await fetch(location.href, {cache: "no-store"});
      if (response.redirected || !response.ok) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const current = document.getElementById("queue");
      const next = page.getElementById("queue");
      if (!next) throw new Error();
      const known = new Set([...current.querySelectorAll("[data-case]")].map(r => r.dataset.case));
      const added = [...next.querySelectorAll('[data-state="new"]')].filter(r => !known.has(r.dataset.case));
      if (current.innerHTML !== next.innerHTML) current.replaceWith(next);
      document.querySelector(".stats").replaceWith(page.querySelector(".stats"));
      notice.textContent = added.length ? "Новых групп в очереди — " + added.length : "";
      if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
        added.forEach(row => row.querySelectorAll("td").forEach(cell =>
          cell.animate([{backgroundColor:"#ffdf51"}, {backgroundColor:"transparent"}], 2500)));
      }
    } catch {
      notice.textContent = "Не удалось обновить очередь. Повтор через 15 секунд.";
    } finally {
      pending = false;
    }
  }
  setInterval(refresh, 15000);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("pageshow", event => {
    if (event.persisted || document.querySelector('[data-state="in_review"]')) refresh();
  });
})();
