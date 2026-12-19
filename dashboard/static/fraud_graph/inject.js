const injection = document.getElementById("inject");
injection.addEventListener("submit", async event => {
  event.preventDefault();
  const button = injection.querySelector("button");
  const status = injection.querySelector("output");
  button.disabled = true;
  try {
    const response = await fetch(injection.action, {method:"POST", body:new FormData(injection)});
    if (response.status !== 202) throw new Error();
    status.value = "События отправлены. Дождитесь автоматического анализа.";
  } catch {
    status.value = "Доставка не подтверждена. Проверьте права и доступность Kafka.";
  } finally {
    button.disabled = false;
  }
});
