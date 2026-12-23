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
  const preview = uploadForm.querySelector("[data-file-preview]");
  const fileName = uploadForm.querySelector("[data-file-name]");
  const fileMeta = uploadForm.querySelector("[data-file-meta]");
  const fileError = uploadForm.querySelector("[data-file-error]");
  const main = uploadForm.querySelector("#main_sku");
  const chosen = uploadForm.querySelector("[data-chosen]");
  const extras = uploadForm.querySelector("[data-extras]");
  const summary = uploadForm.querySelector("[data-summary]");
  const submit = uploadForm.querySelector("button[type=submit]");
  const allowed = [".mp4", ".mov", ".m4v", ".mkv", ".webm"];
  const emptyName = fileName.textContent;
  const emptyMeta = fileMeta.textContent;

  const fileSize = (bytes) => {
    const [value, unit] = bytes >= 1024 ** 3 ? [bytes / 1024 ** 3, "GB"] : bytes >= 1024 ** 2 ? [bytes / 1024 ** 2, "MB"] : [bytes / 1024, "KB"];
    return `${value.toLocaleString("id-ID", { maximumFractionDigits: 1 })} ${unit}`;
  };
  const fileProblem = (file) => {
    if (!allowed.some((ext) => file.name.toLowerCase().endsWith(ext))) return "Format video tidak didukung";
    if (file.size > Number(fileInput.dataset.maxBytes)) return "Video lebih dari 4 GB";
    return "";
  };
  const extraBoxes = extras ? [...extras.querySelectorAll("input[type=checkbox]")] : [];
  const extraCount = () => extraBoxes.filter((b) => b.checked).length;

  const showSummary = () => {
    const file = fileInput.files[0];
    const option = main.selectedOptions[0];
    const parts = [];
    if (file) parts.push(file.name);
    if (option && option.value) parts.push(option.textContent.split(" · ")[0]);
    if (extraCount()) parts.push(`${extraCount()} produk lain`);
    summary.textContent = parts.length ? parts.join(" · ") : "Pilih video dan produk utama";
  };

  const showFile = () => {
    const file = fileInput.files[0];
    const problem = file ? fileProblem(file) : "";
    if (preview.src) URL.revokeObjectURL(preview.src);
    preview.hidden = !file || Boolean(problem);
    if (preview.hidden) preview.removeAttribute("src");
    else preview.src = URL.createObjectURL(file);
    uploadForm.querySelector("[data-file-frame]").hidden = !preview.hidden;
    drop.classList.toggle("has-file", Boolean(file));
    fileName.textContent = file ? file.name : emptyName;
    fileMeta.textContent = file ? fileSize(file.size) : emptyMeta;
    fileError.textContent = problem;
    fileError.hidden = !problem;
    showSummary();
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

  const showChosen = () => {
    const option = main.selectedOptions[0];
    chosen.hidden = !option || !option.value;
    uploadForm.querySelectorAll("[data-pick]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.pick === main.value)));
    if (chosen.hidden) return;
    const image = chosen.querySelector("[data-chosen-image]");
    image.hidden = !option.dataset.image;
    if (option.dataset.image) image.src = option.dataset.image;
    chosen.querySelector("[data-chosen-name]").textContent = option.textContent.split(" · ")[0];
    const meta = [option.dataset.stock && `Stok ${option.dataset.stock}`, option.dataset.sold && `Terjual ${option.dataset.sold} dalam 90 hari`];
    chosen.querySelector("[data-chosen-meta]").textContent = meta.filter(Boolean).join(" · ") || option.value;
  };
  uploadForm.querySelectorAll("[data-pick]").forEach((button) => button.addEventListener("click", () => {
    main.value = button.dataset.pick;
    main.dispatchEvent(new Event("change", { bubbles: true }));
  }));

  const syncExtras = () => {
    if (!extras) return;
    const max = Number(extras.dataset.max);
    extraBoxes.forEach((b) => {
      if (b.value === main.value) b.checked = false;
    });
    const checked = extraCount();
    extraBoxes.forEach((b) => {
      b.disabled = b.value === main.value || (!b.checked && checked >= max);
    });
    extras.querySelector("[data-count]").textContent = checked ? `${checked} dari maksimal ${max}` : `maksimal ${max}`;
  };
  if (extras) {
    const rows = [...extras.querySelectorAll("[data-name]")];
    const noMatch = extras.querySelector("[data-no-match]");
    extras.querySelector("[data-filter]").addEventListener("input", (event) => {
      const query = event.target.value.trim().toLowerCase();
      rows.forEach((row) => {
        row.hidden = query !== "" && !row.querySelector("input").checked && !row.dataset.name.includes(query);
      });
      noMatch.hidden = rows.some((row) => !row.hidden);
    });
    extras.addEventListener("change", () => {
      syncExtras();
      showSummary();
    });
  }
  main.addEventListener("change", () => {
    showChosen();
    syncExtras();
    showSummary();
  });
  showChosen();
  syncExtras();
  showSummary();

  uploadForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (showFile()) return;
    const bar = uploadForm.querySelector("progress");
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
      submit.disabled = false;
      submit.textContent = "Upload gagal, coba lagi";
    };
    bar.hidden = false;
    submit.disabled = true;
    submit.textContent = "Mengunggah...";
    xhr.send(new FormData(uploadForm));
  });
}

const productTools = document.querySelector("[data-product-tools]");
if (productTools) {
  const rows = [...document.querySelectorAll("[data-product-table] tbody tr")];
  const empty = document.querySelector("[data-product-empty]");
  const search = productTools.querySelector("[data-product-search]");
  const buttons = [...productTools.querySelectorAll("[data-product-filter]")];
  const tests = {
    all: () => true,
    "in-stock": (row) => Number(row.dataset.stock) > 0,
    "no-video": (row) => row.dataset.videos === "0",
    "sold-out": (row) => row.dataset.stock === "0",
  };
  let active = "all";
  const apply = () => {
    const query = search.value.trim().toLowerCase();
    rows.forEach((row) => {
      row.hidden = !tests[active](row) || (query !== "" && !row.dataset.name.includes(query));
    });
    empty.hidden = rows.some((row) => !row.hidden);
  };
  buttons.forEach((button) => button.addEventListener("click", () => {
    active = button.dataset.productFilter;
    buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
    apply();
  }));
  search.addEventListener("input", apply);
}
