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
  const fileInput = uploadForm.querySelector("input[type=file]");
  const drop = uploadForm.querySelector("[data-drop]");
  const fileName = uploadForm.querySelector("[data-file-name]");
  const fileMeta = uploadForm.querySelector("[data-file-meta]");
  const fileError = uploadForm.querySelector("[data-file-error]");
  const allowed = [".mp4", ".mov", ".m4v", ".mkv", ".webm"];
  const fileProblem = (file) => {
    if (!allowed.some((ext) => file.name.toLowerCase().endsWith(ext))) return "Format video tidak didukung";
    if (file.size > Number(fileInput.dataset.maxBytes)) return "Video lebih dari 4 GB";
    return "";
  };
  const preview = uploadForm.querySelector("[data-file-preview]");
  const fileSize = (bytes) => {
    const [value, unit] = bytes >= 1024 ** 3 ? [bytes / 1024 ** 3, "GB"] : bytes >= 1024 ** 2 ? [bytes / 1024 ** 2, "MB"] : [bytes / 1024, "KB"];
    return `${value.toLocaleString("id-ID", { maximumFractionDigits: 1 })} ${unit}`;
  };
  const showFile = () => {
    const file = fileInput.files[0];
    const problem = file ? fileProblem(file) : "";
    if (preview.src) URL.revokeObjectURL(preview.src);
    preview.hidden = !file || Boolean(problem);
    if (preview.hidden) preview.removeAttribute("src");
    else preview.src = URL.createObjectURL(file);
    drop.classList.toggle("has-file", Boolean(file));
    fileName.textContent = file ? file.name : "Pilih atau seret video ke sini";
    fileMeta.textContent = file ? fileSize(file.size) : "MP4, MOV, M4V, MKV, atau WEBM, maksimal 4 GB";
    fileError.textContent = problem;
    fileError.hidden = !problem;
    return problem;
  };
  fileInput.addEventListener("change", showFile);
  ["dragenter", "dragover"].forEach((type) => drop.addEventListener(type, (event) => {
    event.preventDefault();
    drop.classList.add("dragging");
  }));
  ["dragleave", "drop"].forEach((type) => drop.addEventListener(type, () => drop.classList.remove("dragging")));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    if (!event.dataTransfer.files.length) return;
    fileInput.files = event.dataTransfer.files;
    showFile();
  });

  const main = uploadForm.querySelector("#main_sku");
  const chosen = uploadForm.querySelector("[data-chosen]");
  const showChosen = () => {
    const option = main.selectedOptions[0];
    chosen.hidden = !option || !option.value;
    if (chosen.hidden) return;
    const image = chosen.querySelector("[data-chosen-image]");
    image.hidden = !option.dataset.image;
    if (option.dataset.image) image.src = option.dataset.image;
    chosen.querySelector("[data-chosen-name]").textContent = option.textContent.split(" · ")[0];
    const meta = [option.dataset.stock && `Stok ${option.dataset.stock}`, option.dataset.sold && `Terjual ${option.dataset.sold} dalam 90 hari`];
    chosen.querySelector("[data-chosen-meta]").textContent = meta.filter(Boolean).join(" · ") || option.value;
  };
  main.addEventListener("change", showChosen);
  showChosen();

  uploadForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (showFile()) return;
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
