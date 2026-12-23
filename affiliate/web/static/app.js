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
  const extras = uploadForm.querySelector("[data-extras]");
  const summary = uploadForm.querySelector("[data-summary]");
  const submit = uploadForm.querySelector("button[type=submit]");
  const allowed = [".mp4", ".mov", ".m4v", ".mkv", ".webm"];
  const fileButton = uploadForm.querySelector("[data-file-button]");
  const emptyName = fileName.textContent;
  let previewUrl = "";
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
    const parts = [file ? file.name : "Video belum dipilih", option && option.value ? option.textContent.split(" · ")[0] : "Produk utama belum dipilih"];
    if (extraCount()) parts.push(`${extraCount()} produk lain`);
    summary.textContent = parts.join(" · ");
    summary.classList.toggle("incomplete", !file || !main.value);
    if (fileError.dataset.missing && file && main.value) {
      fileError.hidden = true;
      delete fileError.dataset.missing;
    }
  };

  const words = (text) => text.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 2);
  const guessMain = (file) => {
    if (main.value) return;
    const tokens = new Set(words(file.name.replace(/\.[^.]+$/, "")));
    let best = null;
    let bestScore = 0;
    let tie = false;
    [...main.options].filter((o) => o.value).forEach((option) => {
      const name = words(option.textContent.split(" · ")[0]);
      if (!name.length || !(tokens.has(name[0]) || tokens.has(option.value.toLowerCase()))) return;
      const score = name.filter((w) => tokens.has(w)).length + 1;
      if (score > bestScore) [best, bestScore, tie] = [option, score, false];
      else if (score === bestScore) tie = true;
    });
    if (best && !tie) {
      main.value = best.value;
      main.dispatchEvent(new Event("change", { bubbles: true }));
    }
  };

  const showFile = () => {
    const file = fileInput.files[0];
    const problem = file ? fileProblem(file) : "";
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = "";
    preview.hidden = !file || Boolean(problem);
    if (preview.hidden) {
      preview.removeAttribute("src");
    } else {
      previewUrl = URL.createObjectURL(file);
      preview.src = `${previewUrl}#t=0.1`;
    }
    fileButton.textContent = file ? "Ganti video" : "Pilih video";
    uploadForm.querySelector("[data-file-frame]").hidden = !preview.hidden;
    drop.classList.toggle("has-file", Boolean(file));
    fileName.textContent = file ? file.name : emptyName;
    fileMeta.textContent = file ? fileSize(file.size) : emptyMeta;
    fileError.textContent = problem;
    fileError.hidden = !problem;
    showSummary();
    return problem;
  };
  fileInput.addEventListener("change", () => {
    if (!showFile() && fileInput.files[0]) guessMain(fileInput.files[0]);
  });
  drop.addEventListener("click", (event) => {
    if (!event.target.closest("video, label")) fileInput.click();
  });
  ["dragenter", "dragover"].forEach((type) => drop.addEventListener(type, (event) => {
    event.preventDefault();
    drop.classList.add("dragging");
  }));
  ["dragleave", "drop"].forEach((type) => drop.addEventListener(type, () => drop.classList.remove("dragging")));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    if (!event.dataTransfer.files.length) return;
    fileInput.files = event.dataTransfer.files;
    if (!showFile()) guessMain(fileInput.files[0]);
  });

  const combo = uploadForm.querySelector("[data-combo]");
  const trigger = combo.querySelector("[data-combo-trigger]");
  const panel = combo.querySelector("[data-combo-panel]");
  const comboSearch = combo.querySelector("[data-combo-search]");
  const comboEmpty = combo.querySelector("[data-combo-empty]");
  const comboRows = [...combo.querySelectorAll("[role=option]")];
  let activeRow = null;
  uploadForm.querySelector("[data-native-select]").hidden = true;
  combo.hidden = false;

  const visibleRows = () => comboRows.filter((row) => !row.hidden);
  const setActive = (row) => {
    if (activeRow) activeRow.classList.remove("active");
    activeRow = row;
    if (!row) return;
    row.classList.add("active");
    row.scrollIntoView({ block: "nearest" });
  };
  const closeCombo = () => {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  };
  const openCombo = () => {
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    comboSearch.value = "";
    comboRows.forEach((row) => { row.hidden = false; });
    comboEmpty.hidden = true;
    setActive(comboRows.find((row) => row.dataset.value === main.value) || comboRows[0]);
    comboSearch.focus();
  };
  const choose = (row) => {
    main.value = row.dataset.value;
    main.dispatchEvent(new Event("change", { bubbles: true }));
    closeCombo();
    trigger.focus();
  };
  const showChosen = () => {
    const row = comboRows.find((r) => r.dataset.value === main.value);
    comboRows.forEach((r) => r.setAttribute("aria-selected", String(r === row)));
    uploadForm.querySelectorAll("[data-pick]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.pick === main.value)));
    const image = combo.querySelector("[data-combo-image]");
    image.hidden = !row || !row.dataset.image;
    if (!image.hidden) image.src = row.dataset.image;
    combo.querySelector("[data-combo-label]").textContent = row ? row.dataset.label : "Pilih produk";
    combo.querySelector("[data-combo-meta]").textContent = row ? row.dataset.meta : "";
    trigger.classList.toggle("has-value", Boolean(row));
  };

  trigger.addEventListener("click", () => (panel.hidden ? openCombo() : closeCombo()));
  uploadForm.querySelector("#main-label").addEventListener("click", (event) => {
    event.preventDefault();
    openCombo();
  });
  comboSearch.addEventListener("input", () => {
    const query = comboSearch.value.trim().toLowerCase();
    comboRows.forEach((row) => { row.hidden = query !== "" && !row.dataset.name.includes(query); });
    comboEmpty.hidden = visibleRows().length > 0;
    setActive(visibleRows()[0] || null);
  });
  comboSearch.addEventListener("keydown", (event) => {
    const rows = visibleRows();
    const index = rows.indexOf(activeRow);
    if (event.key === "ArrowDown") setActive(rows[Math.min(index + 1, rows.length - 1)] || null);
    else if (event.key === "ArrowUp") setActive(rows[Math.max(index - 1, 0)] || null);
    else if (event.key === "Enter" && activeRow) choose(activeRow);
    else if (event.key === "Escape") {
      closeCombo();
      trigger.focus();
    } else return;
    event.preventDefault();
  });
  comboRows.forEach((row) => {
    row.addEventListener("click", () => choose(row));
    row.addEventListener("mousemove", () => { if (activeRow !== row) setActive(row); });
  });
  document.addEventListener("click", (event) => {
    if (!panel.hidden && !combo.contains(event.target) && !event.target.closest("#main-label")) closeCombo();
  });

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
    const missing = !fileInput.files[0] ? "Pilih video dulu" : !main.value ? "Pilih produk utama dulu" : "";
    fileError.textContent = missing;
    fileError.hidden = !missing;
    if (missing) fileError.dataset.missing = "1";
    if (missing) {
      if (!main.value && fileInput.files[0]) openCombo();
      return;
    }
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
