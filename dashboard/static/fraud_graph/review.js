(() => {
  const form = document.getElementById("review-form");
  const badge = document.querySelector(".case-head__status");
  const output = form.querySelector("output");
  const token = Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, "0")).join("");
  const payload = action => new URLSearchParams({
    csrfmiddlewaretoken: form.elements.csrfmiddlewaretoken.value, action, token
  });
  let busy = false;
  let active = true;
  function access(allowed, message) {
    output.textContent = message;
    form.querySelectorAll("button").forEach(button => { button.disabled = !allowed; });
  }
  async function claim() {
    if (busy || !active) return;
    busy = true;
    try {
      const response = await fetch(form.dataset.review, {method: "POST", body: payload("claim")});
      const result = await response.json();
      if (!response.ok) {
        access(false, result.detail + " Обновите карточку.");
        return;
      }
      badge.classList.remove("new");
      badge.classList.add("in_review");
      badge.textContent = result.label;
      access(true, "Карточка закреплена за вами.");
    } catch {
      access(false, "Не удалось закрепить карточку. Обновите страницу.");
    } finally {
      busy = false;
    }
  }
  access(false, "Проверяем доступ…");
  let inFlight = claim();
  setInterval(() => { if (!busy && active) inFlight = claim(); }, 30000);
  let released = false;
  document.querySelector(".section-head .small-link").addEventListener("click", async event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault();
    const url = event.currentTarget.href;
    active = false;
    const release = async () => {
      await inFlight;
      const response = await fetch(form.dataset.review, {
        method: "POST", body: payload("release"), keepalive: true
      });
      released = response.ok;
    };
    try {
      await Promise.race([release(), new Promise(resolve => setTimeout(resolve, 1500))]);
    } finally {
      location.assign(url);
    }
  });
  window.addEventListener("pagehide", () => {
    active = false;
    if (!released) navigator.sendBeacon(form.dataset.review, payload("release"));
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) { active = true; released = false; inFlight = claim(); }
  });
})();
