document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  const source = document.getElementById(button.dataset.copy);
  await navigator.clipboard.writeText(source.value ?? source.textContent);
  const label = button.textContent;
  button.textContent = "Tersalin";
  setTimeout(() => { button.textContent = label; }, 1500);
});

const refresh = document.querySelector("[data-refresh]");
if (refresh) {
  setInterval(() => {
    if (!document.hidden) location.reload();
  }, Number(refresh.dataset.refresh) * 1000);
}

document.addEventListener("submit", (event) => {
  const question = event.target.dataset.confirm;
  if (question && !confirm(question)) event.preventDefault();
});
