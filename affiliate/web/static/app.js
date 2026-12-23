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

const extras = document.querySelector("[data-extras]");
if (extras) {
  const max = Number(extras.dataset.max);
  const boxes = [...extras.querySelectorAll("input[type=checkbox]")];
  const count = extras.querySelector("[data-count]");
  const main = document.getElementById("main_sku");
  const sync = () => {
    const checked = boxes.filter((b) => b.checked && b.value !== main.value).length;
    boxes.forEach((b) => {
      const isMain = b.value === main.value;
      if (isMain) b.checked = false;
      b.disabled = isMain || (!b.checked && checked >= max);
    });
    count.textContent = checked ? `(${checked} dari maksimal ${max})` : `(maksimal ${max})`;
  };
  extras.querySelector("[data-filter]").addEventListener("input", (event) => {
    const query = event.target.value.trim().toLowerCase();
    extras.querySelectorAll("[data-name]").forEach((row) => {
      const checked = row.querySelector("input").checked;
      row.hidden = query !== "" && !checked && !row.dataset.name.includes(query);
    });
  });
  extras.addEventListener("change", sync);
  main.addEventListener("change", sync);
  sync();
}
