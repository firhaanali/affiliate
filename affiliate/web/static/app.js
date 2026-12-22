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

const uploadForm = document.querySelector("form[data-upload]");
if (uploadForm) {
  uploadForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const bar = uploadForm.querySelector("progress");
    const button = uploadForm.querySelector("button");
    const xhr = new XMLHttpRequest();
    xhr.open("POST", uploadForm.action);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) bar.value = (e.loaded / e.total) * 100;
    };
    xhr.onload = () => {
      if (xhr.status < 400) {
        location.href = xhr.responseURL;
      } else {
        document.open();
        document.write(xhr.responseText);
        document.close();
      }
    };
    xhr.onerror = () => {
      button.disabled = false;
      button.textContent = "Upload gagal, coba lagi";
    };
    bar.hidden = false;
    button.disabled = true;
    button.textContent = "Mengunggah...";
    xhr.send(new FormData(uploadForm));
  });
}
