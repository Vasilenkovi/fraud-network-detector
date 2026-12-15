(() => {
  const slider = document.querySelector(".filters .range");
  if (slider) {
    // An empty threshold includes groups without a calculated score.
    const threshold = document.getElementById("id_risk_min");
    slider.addEventListener("input", () => { threshold.value = slider.value; });
    threshold.addEventListener("input", () => { slider.value = threshold.value || 0; });
  }

  const table = document.querySelector("[data-selectable]");
  if (!table) return;
  const panel = document.querySelector(".tx-details");
  const boxes = [...table.querySelectorAll("tbody input[type=checkbox]")];
  const all = table.querySelector("[data-select-all]");
  const counter = document.querySelector("[data-selected-count]");
  all.disabled = !boxes.length;

  function sync() {
    const count = boxes.filter(box => box.checked).length;
    for (const box of boxes) box.closest("tr").classList.toggle("is-selected", box.checked);
    counter.textContent = count;
    all.checked = count > 0 && count === boxes.length;
    all.indeterminate = count > 0 && count < boxes.length;
  }

  function show(row) {
    table.querySelector(".current")?.classList.remove("current");
    row.classList.add("current");
    panel.replaceChildren(row.querySelector("template").content.cloneNode(true));
  }

  all.addEventListener("change", () => {
    for (const box of boxes) box.checked = all.checked;
    sync();
  });
  for (const box of boxes) {
    const row = box.closest("tr");
    box.addEventListener("change", () => {
      show(row);
      sync();
    });
    row.addEventListener("click", event => {
      if (!event.target.closest("a, input, button")) box.click();
    });
  }
  if (boxes.length) boxes[0].closest("tr").classList.add("current");
  sync();
})();
