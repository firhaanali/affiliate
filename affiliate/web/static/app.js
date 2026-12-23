document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  const source = document.getElementById(button.dataset.copy);
  await navigator.clipboard.writeText(source.value ?? source.textContent);
  const label = button.textContent;
  button.textContent = "Copied";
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

const VIDEO_TYPES = [".mp4", ".mov", ".m4v", ".mkv", ".webm"];
const fileSize = (bytes) => {
  const [value, unit] = bytes >= 1024 ** 3 ? [bytes / 1024 ** 3, "GB"] : bytes >= 1024 ** 2 ? [bytes / 1024 ** 2, "MB"] : [bytes / 1024, "KB"];
  return `${value.toLocaleString("en-US", { maximumFractionDigits: 1 })} ${unit}`;
};
const fileProblem = (file, maxBytes) => {
  if (!VIDEO_TYPES.some((ext) => file.name.toLowerCase().endsWith(ext))) return "This video format is not supported";
  if (file.size > maxBytes) return "The video is larger than 4 GB";
  return "";
};
const words = (text) => text.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 2);
const guessSku = (fileName, products) => {
  const tokens = new Set(words(fileName.replace(/\.[^.]+$/, "")));
  let best = "";
  let bestScore = 0;
  let tie = false;
  products.forEach(({ sku, name }) => {
    const parts = words(name);
    if (!parts.length || !(tokens.has(parts[0]) || tokens.has(sku.toLowerCase()))) return;
    const score = parts.filter((w) => tokens.has(w)).length + 1;
    if (score > bestScore) [best, bestScore, tie] = [sku, score, false];
    else if (score === bestScore) tie = true;
  });
  return tie ? "" : best;
};

const makeCombo = (combo, onChange) => {
  const trigger = combo.querySelector("[data-combo-trigger]");
  const panel = combo.querySelector("[data-combo-panel]");
  const search = combo.querySelector("[data-combo-search]");
  const empty = combo.querySelector("[data-combo-empty]");
  const rows = [...combo.querySelectorAll("[role=option]")];
  let active = null;
  let value = "";

  const visible = () => rows.filter((row) => !row.hidden);
  const setActive = (row) => {
    if (active) active.classList.remove("active");
    active = row;
    if (!row) return;
    row.classList.add("active");
    row.scrollIntoView({ block: "nearest" });
  };
  const close = () => {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  };
  const open = () => {
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    search.value = "";
    rows.forEach((row) => { row.hidden = false; });
    empty.hidden = true;
    setActive(rows.find((row) => row.dataset.value === value) || rows[0]);
    search.focus();
  };
  const show = () => {
    const row = rows.find((r) => r.dataset.value === value);
    rows.forEach((r) => r.setAttribute("aria-selected", String(r === row)));
    const image = combo.querySelector("[data-combo-image]");
    image.hidden = !row || !row.dataset.image;
    if (!image.hidden) image.src = row.dataset.image;
    combo.querySelector("[data-combo-label]").textContent = row ? row.dataset.label : "Choose product";
    combo.querySelector("[data-combo-meta]").textContent = row ? row.dataset.meta : "";
    trigger.classList.toggle("has-value", Boolean(row));
  };
  const set = (next) => {
    value = next;
    show();
  };
  const choose = (row) => {
    set(row.dataset.value);
    close();
    trigger.focus();
    onChange(value);
  };

  trigger.addEventListener("click", () => (panel.hidden ? open() : close()));
  search.addEventListener("input", () => {
    const query = search.value.trim().toLowerCase();
    rows.forEach((row) => { row.hidden = query !== "" && !row.dataset.name.includes(query); });
    empty.hidden = visible().length > 0;
    setActive(visible()[0] || null);
  });
  search.addEventListener("keydown", (event) => {
    const list = visible();
    const index = list.indexOf(active);
    if (event.key === "ArrowDown") setActive(list[Math.min(index + 1, list.length - 1)] || null);
    else if (event.key === "ArrowUp") setActive(list[Math.max(index - 1, 0)] || null);
    else if (event.key === "Enter" && active) choose(active);
    else if (event.key === "Escape") {
      close();
      trigger.focus();
    } else return;
    event.preventDefault();
  });
  rows.forEach((row) => {
    row.addEventListener("click", () => choose(row));
    row.addEventListener("mousemove", () => { if (active !== row) setActive(row); });
  });
  document.addEventListener("click", (event) => {
    if (!panel.hidden && !combo.contains(event.target) && !event.target.closest("[data-combo-opener]")) close();
  });
  show();
  return {
    get value() { return value; },
    set,
    open,
    products: () => rows.map((row) => ({ sku: row.dataset.value, name: row.dataset.label })),
  };
};

const pickForm = document.querySelector("form[data-pick-product]");
if (pickForm) {
  const select = pickForm.querySelector("select");
  makeCombo(pickForm.querySelector("[data-combo]"), (sku) => { select.value = sku; });
  pickForm.querySelector("[data-native-select]").hidden = true;
  pickForm.querySelector("[data-combo]").hidden = false;
}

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
  const fileButton = uploadForm.querySelector("[data-file-button]");
  const maxBytes = Number(fileInput.dataset.maxBytes);
  const emptyName = fileName.textContent;
  const emptyMeta = fileMeta.textContent;
  let previewUrl = "";

  const extraBoxes = extras ? [...extras.querySelectorAll("input[type=checkbox]")] : [];
  const extraCount = () => extraBoxes.filter((b) => b.checked).length;

  const showSummary = () => {
    const file = fileInput.files[0];
    const option = main.selectedOptions[0];
    const parts = [file ? file.name : "No video chosen", option && option.value ? option.textContent.split(" · ")[0] : "No main product chosen"];
    if (extraCount()) parts.push(`${extraCount()} other products`);
    summary.textContent = parts.join(" · ");
    summary.classList.toggle("incomplete", !file || !main.value);
    if (fileError.dataset.missing && file && main.value) {
      fileError.hidden = true;
      delete fileError.dataset.missing;
    }
  };

  const setMain = (sku) => {
    main.value = sku;
    main.dispatchEvent(new Event("change", { bubbles: true }));
  };
  const combo = makeCombo(uploadForm.querySelector("[data-combo]"), setMain);
  uploadForm.querySelector("[data-native-select]").hidden = true;
  uploadForm.querySelector("[data-combo]").hidden = false;

  const guessMain = (file) => {
    if (main.value) return;
    const sku = guessSku(file.name, combo.products());
    if (sku) setMain(sku);
  };

  const showFile = () => {
    const file = fileInput.files[0];
    const problem = file ? fileProblem(file, maxBytes) : "";
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = "";
    preview.hidden = !file || Boolean(problem);
    if (preview.hidden) {
      preview.removeAttribute("src");
    } else {
      previewUrl = URL.createObjectURL(file);
      preview.src = `${previewUrl}#t=0.1`;
    }
    fileButton.textContent = file ? "Change video" : "Choose video";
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

  uploadForm.querySelector("#main-label").addEventListener("click", (event) => {
    event.preventDefault();
    combo.open();
  });
  uploadForm.querySelectorAll("[data-pick]").forEach((button) => button.addEventListener("click", () => setMain(button.dataset.pick)));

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
    extras.querySelector("[data-count]").textContent = checked ? `${checked} of up to ${max}` : `up to ${max}`;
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
  const showChosen = () => {
    combo.set(main.value);
    uploadForm.querySelectorAll("[data-pick]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.pick === main.value)));
  };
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
    const missing = !fileInput.files[0] ? "Choose a video first" : !main.value ? "Choose the main product first" : "";
    fileError.textContent = missing;
    fileError.hidden = !missing;
    if (missing) {
      fileError.dataset.missing = "1";
      if (!main.value && fileInput.files[0]) combo.open();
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
      submit.textContent = "Upload failed, try again";
    };
    bar.hidden = false;
    submit.disabled = true;
    submit.textContent = "Uploading...";
    xhr.send(new FormData(uploadForm));
  });
}

const batchForm = document.querySelector("form[data-batch]");
if (batchForm) {
  const input = batchForm.querySelector("input[type=file]");
  const drop = batchForm.querySelector("[data-drop]");
  const list = batchForm.querySelector("[data-rows]");
  const listPanel = batchForm.querySelector("[data-batch-panel]");
  const template = document.querySelector("[data-row-template]");
  const summary = batchForm.querySelector("[data-summary]");
  const submit = batchForm.querySelector("button[type=submit]");
  const maxBytes = Number(input.dataset.maxBytes);
  const items = [];
  let sending = false;

  const RESULTS = {
    uploaded: "Queued",
    duplicate: "Already uploaded before",
    queued_later: "Saved, processed once the worker runs",
  };

  const setStatus = (item, text, kind = "") => {
    item.status.textContent = text;
    item.status.className = `batch-status ${kind}`;
  };
  const pending = () => items.filter((item) => !item.done && !item.problem);
  const refresh = () => {
    listPanel.hidden = items.length === 0;
    const waiting = pending();
    const missing = waiting.filter((item) => !item.combo.value).length;
    const done = items.filter((item) => item.done).length;
    const parts = [];
    if (waiting.length) parts.push(`${waiting.length} ready to upload`);
    if (missing) parts.push(`${missing} without a product`);
    if (done) parts.push(`${done} done`);
    summary.textContent = parts.length ? parts.join(" · ") : "Choose the videos to upload";
    summary.classList.toggle("incomplete", !waiting.length || missing > 0);
    if (!sending) {
      submit.disabled = !waiting.length;
      submit.textContent = waiting.length ? `Upload ${waiting.length} ${waiting.length === 1 ? "video" : "videos"}` : "Upload all";
    }
  };

  const addFile = (file) => {
    if (items.some((item) => item.file.name === file.name && item.file.size === file.size)) return;
    const row = template.content.firstElementChild.cloneNode(true);
    const item = { file, row, status: row.querySelector("[data-row-status]"), done: false };
    item.problem = fileProblem(file, maxBytes);
    item.url = item.problem ? "" : URL.createObjectURL(file);
    const preview = row.querySelector("[data-row-preview]");
    if (item.url) preview.src = `${item.url}#t=0.1`;
    else preview.replaceWith(Object.assign(document.createElement("span"), { className: "frame" }));
    row.querySelector("[data-row-name]").textContent = file.name;
    row.querySelector("[data-row-meta]").textContent = fileSize(file.size);
    item.combo = makeCombo(row.querySelector("[data-combo]"), () => {
      if (!item.done) setStatus(item, "");
      refresh();
    });
    item.combo.set(guessSku(file.name, item.combo.products()));
    if (item.problem) setStatus(item, item.problem, "error");
    row.querySelector("[data-row-remove]").addEventListener("click", () => {
      if (sending) return;
      if (item.url) URL.revokeObjectURL(item.url);
      items.splice(items.indexOf(item), 1);
      row.remove();
      refresh();
    });
    items.push(item);
    list.append(row);
  };
  const addFiles = (files) => {
    [...files].forEach(addFile);
    input.value = "";
    refresh();
  };

  input.addEventListener("change", () => addFiles(input.files));
  drop.addEventListener("click", (event) => {
    if (!event.target.closest("label")) input.click();
  });
  ["dragenter", "dragover"].forEach((type) => drop.addEventListener(type, (event) => {
    event.preventDefault();
    drop.classList.add("dragging");
  }));
  ["dragleave", "drop"].forEach((type) => drop.addEventListener(type, () => drop.classList.remove("dragging")));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    addFiles(event.dataTransfer.files);
  });

  const send = (item) => new Promise((resolve) => {
    const data = new FormData();
    data.append("file", item.file);
    data.append("main_sku", item.combo.value);
    batchForm.querySelectorAll("[data-shared] input:checked").forEach((box) => data.append(box.name, box.value));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", batchForm.action);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) setStatus(item, `Uploading ${Math.round((e.loaded / e.total) * 100)}%`);
    };
    xhr.onload = () => {
      let body = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        body = {};
      }
      if (xhr.status < 400 && body.video_id) {
        item.done = true;
        item.row.classList.add("done");
        setStatus(item, "", "ok");
        item.status.append(`${RESULTS[body.result] || "Done"} · `,
          Object.assign(document.createElement("a"), { href: `/videos/${body.video_id}`, textContent: "Open" }));
      } else {
        setStatus(item, body.error || "Upload failed, try again", "error");
      }
      resolve();
    };
    xhr.onerror = () => {
      setStatus(item, "Connection lost, try again", "error");
      resolve();
    };
    setStatus(item, "Uploading 0%");
    xhr.send(data);
  });

  batchForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const waiting = pending();
    const missing = waiting.filter((item) => !item.combo.value);
    if (missing.length) {
      missing.forEach((item) => setStatus(item, "Choose a product first", "error"));
      missing[0].combo.open();
      return;
    }
    sending = true;
    submit.disabled = true;
    submit.textContent = "Uploading...";
    for (const item of waiting) await send(item);
    sending = false;
    refresh();
  });
  refresh();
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
