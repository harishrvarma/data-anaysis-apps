const state = {
  optionFiles: [],
  jsonFiles: [],
  attributes: [],
  selectedAttributes: new Set(),
  brands: [],
  selectedBrands: new Set(),
  selectedJson: "",
  selectedOptionFile: "",
  resultId: "",
  busy: false,
  resultRows: [],
  resultAttributes: [],
};

const els = {
  statusChip: document.getElementById("statusChip"),
  alertBox: document.getElementById("alertBox"),
  optionFileSelect: document.getElementById("optionFileSelect"),
  attrSearchInput: document.getElementById("attrSearchInput"),
  attributeList: document.getElementById("attributeList"),
  attrCountBadge: document.getElementById("attrCountBadge"),
  attrSelectedMeta: document.getElementById("attrSelectedMeta"),
  jsonFileSelect: document.getElementById("jsonFileSelect"),
  uploadBtn: document.getElementById("uploadBtn"),
  uploadInput: document.getElementById("uploadInput"),
  removeBtn: document.getElementById("removeBtn"),
  exportBtn: document.getElementById("exportBtn"),
  exportLlmBtn: document.getElementById("exportLlmBtn"),
  executeBtn: document.getElementById("executeBtn"),
  brandSummary: document.getElementById("brandSummary"),
  brandTableWrap: document.getElementById("brandTableWrap"),
  brandSelectAllBtn: document.getElementById("brandSelectAllBtn"),
  brandSelectNoneBtn: document.getElementById("brandSelectNoneBtn"),
  attrSelectAllBtn: document.getElementById("attrSelectAllBtn"),
  attrSelectNoneBtn: document.getElementById("attrSelectNoneBtn"),
  resultSummary: document.getElementById("resultSummary"),
  resultTableWrap: document.getElementById("resultTableWrap"),
  sourceModal: document.getElementById("sourceModal"),
  sourceModalTitle: document.getElementById("sourceModalTitle"),
  sourceModalMeta: document.getElementById("sourceModalMeta"),
  sourceModalBody: document.getElementById("sourceModalBody"),
  sourceModalClose: document.getElementById("sourceModalClose"),
};

function setStatus(text) {
  els.statusChip.textContent = text;
}

function showAlert(message, kind = "error") {
  els.alertBox.textContent = message;
  els.alertBox.classList.toggle("success", kind === "success");
  els.alertBox.classList.remove("hidden");
}

function clearAlert() {
  els.alertBox.classList.add("hidden");
  els.alertBox.textContent = "";
}

function setBusy(busy, label) {
  state.busy = busy;
  if (label) setStatus(label);
  updateActionState();
}

function updateActionState() {
  const hasJson = Boolean(state.selectedJson);
  els.removeBtn.disabled = state.busy || !hasJson;
  els.executeBtn.disabled = state.busy;
  els.exportBtn.disabled = state.busy || !state.resultId;
  els.exportLlmBtn.disabled = state.busy || !state.resultId;
  els.uploadBtn.disabled = state.busy;
  els.brandSelectAllBtn.disabled = state.busy || state.brands.length === 0;
  els.brandSelectNoneBtn.disabled = state.busy || state.brands.length === 0;
}

function fillSelect(select, files, placeholder) {
  select.innerHTML = "";
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = placeholder;
  select.appendChild(blank);
  files.forEach((file) => {
    const option = document.createElement("option");
    option.value = file.name;
    option.textContent = file.name;
    select.appendChild(option);
  });
}

function renderAttributes() {
  const query = els.attrSearchInput.value.trim().toLowerCase();
  const visible = state.attributes.filter((attr) => {
    const hay = `${attr.display} ${attr.code} ${attr.label}`.toLowerCase();
    return !query || hay.includes(query);
  });
  els.attrCountBadge.textContent = String(state.attributes.length);
  els.attrSelectedMeta.textContent = `${state.selectedAttributes.size} selected`;
  if (!visible.length) {
    els.attributeList.innerHTML = `<div class="empty">No attributes found.</div>`;
    return;
  }
  els.attributeList.innerHTML = visible
    .map((attr) => {
      const checked = state.selectedAttributes.has(attr.id) ? "checked" : "";
      return `<label class="attr-row">
        <input type="checkbox" data-attr-id="${escapeAttr(attr.id)}" ${checked} />
        <span>${escapeHtml(attr.display)}</span>
        <span class="attr-meta">${attr.option_count} options</span>
      </label>`;
    })
    .join("");
}

function renderBrands() {
  if (!state.selectedJson) {
    els.brandTableWrap.innerHTML = `<div class="empty">No JSON file selected.</div>`;
    els.brandSummary.textContent = "Select a JSON file to list brands.";
    delete els.brandSummary.dataset.base;
    return;
  }
  if (!state.brands.length) {
    els.brandTableWrap.innerHTML = `<div class="empty">No items found in the selected JSON file.</div>`;
    return;
  }
  const rows = state.brands
    .map((row) => {
      const checked = state.selectedBrands.has(row.brand) ? "checked" : "";
      return `<tr class="brand-row" data-brand="${escapeAttr(row.brand)}">
        <td class="check-col"><input type="checkbox" data-brand="${escapeAttr(row.brand)}" ${checked} /></td>
        <td class="brand-name">${escapeHtml(row.brand)}</td>
        <td class="items-col">${row.total_items.toLocaleString()}</td>
      </tr>`;
    })
    .join("");
  els.brandTableWrap.innerHTML = `<table class="brand-table">
    <thead>
      <tr>
        <th class="check-col" aria-label="Select"></th>
        <th>Brand</th>
        <th class="items-col">Items</th>
      </tr>
    </thead>
    <tbody>${rows}</tbody>
  </table>`;
  updateBrandSummary();
}

function updateBrandSummary() {
  if (!state.selectedJson || !state.brands.length) return;
  const base = els.brandSummary.dataset.base
    || els.brandSummary.textContent.replace(/\s*\|\s*\d+ brand\(s\) selected\.?$/, "");
  els.brandSummary.dataset.base = base;
  els.brandSummary.textContent = `${base} · ${state.selectedBrands.size} selected`;
}

function renderResults(payload) {
  const rightPanel = document.querySelector(".right-panel");
  if (!payload) {
    rightPanel.classList.remove("has-results");
    state.resultRows = [];
    state.resultAttributes = [];
    closeSourceModal();
    els.resultTableWrap.innerHTML = `<div class="empty-state">
      <div class="empty-title">Ready to extract</div>
      <ol class="empty-steps">
        <li>Select one or more attributes on the left</li>
        <li>Choose brands in the list beside this panel</li>
        <li>Click <strong>Execute</strong> to extract matching options</li>
        <li>Use <strong>Export</strong> for Excel with values and source fields</li>
      </ol>
    </div>`;
    els.resultSummary.textContent = "Run Execute to generate results for the selected file, attributes, and brands.";
    return;
  }
  rightPanel.classList.add("has-results");
  state.resultRows = payload.rows || [];
  state.resultAttributes = payload.attributes || [];
  const matched = Number(payload.matched_items || 0);
  const extra = payload.total_items > payload.preview_count
    ? ` Showing ${payload.preview_count.toLocaleString()} preview rows. Export includes all ${payload.total_items.toLocaleString()} items.`
    : "";
  const matchNote = matched
    ? `${matched.toLocaleString()} item(s) have matched attribute values.`
    : "No matching attribute options were found in the selected items.";
  els.resultSummary.textContent = `${payload.total_items.toLocaleString()} item(s) extracted from ${payload.json_file}. ${matchNote}${extra}`;
  els.resultSummary.title = els.resultSummary.textContent;

  const headers = ["Brand", "MPN", "Category"];
  payload.attributes.forEach((attr) => {
    headers.push(attr.label);
    headers.push(`${attr.label} Source`);
  });
  const body = payload.rows
    .map((row, rowIndex) => {
      const cells = [
        `<td title="${escapeAttr(row.brand)}">${escapeHtml(row.brand)}</td>`,
        `<td title="${escapeAttr(row.mpn)}">${escapeHtml(row.mpn)}</td>`,
        `<td title="${escapeAttr(row.category)}">${escapeHtml(row.category)}</td>`,
      ];
      payload.attributes.forEach((attr) => {
        const value = row.attributes[attr.id] || "";
        const source = (row.sources && row.sources[attr.id]) || "";
        cells.push(value
          ? `<td title="${escapeAttr(value)}">${escapeHtml(value)}</td>`
          : `<td class="result-empty">—</td>`);
        if (source) {
          cells.push(`<td class="source-cell">
            <span class="source-text" title="${escapeAttr(source)}">${escapeHtml(source)}</span>
            <button type="button" class="source-icon-btn" data-row-index="${rowIndex}" data-attr-id="${escapeAttr(attr.id)}" title="View row fields and highlight sources" aria-label="View source details">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5c-7 0-10 7-10 7s3 7 10 7 10-7 10-7-3-7-10-7zm0 11a4 4 0 1 1 0-8 4 4 0 0 1 0 8z"/><circle cx="12" cy="12" r="2.2"/></svg>
            </button>
          </td>`);
        } else {
          cells.push(`<td class="result-empty">—</td>`);
        }
      });
      return `<tr>${cells.join("")}</tr>`;
    })
    .join("");
  els.resultTableWrap.innerHTML = `<table>
    <thead><tr>${headers.map((h) => `<th>${escapeHtml(h)}</th>`).join("")}</tr></thead>
    <tbody>${body || `<tr><td colspan="${headers.length}" class="empty">No matching items.</td></tr>`}</tbody>
  </table>`;
  els.resultTableWrap.scrollTop = 0;
  els.resultTableWrap.scrollLeft = 0;
}

function closeSourceModal() {
  if (!els.sourceModal) return;
  els.sourceModal.classList.add("hidden");
  els.sourceModal.setAttribute("aria-hidden", "true");
}

function openSourceModal(rowIndex, attrId) {
  const row = state.resultRows[rowIndex];
  if (!row) return;
  const attr = state.resultAttributes.find((item) => item.id === attrId);
  const sourceFields = (row.source_fields && row.source_fields[attrId]) || [];
  const extractedValue = (row.attributes && row.attributes[attrId]) || "";
  const highlight = new Set(sourceFields.map((name) => String(name).toLowerCase()));

  els.sourceModalTitle.textContent = attr ? attr.label : "Attribute";
  els.sourceModalMeta.textContent = extractedValue
    ? `Extracted: ${extractedValue}`
    : "No extracted value";

  const fields = Array.isArray(row.fields) ? [...row.fields] : [];
  fields.sort((a, b) => {
    const aHit = highlight.has(String(a.field || "").toLowerCase()) ? 0 : 1;
    const bHit = highlight.has(String(b.field || "").toLowerCase()) ? 0 : 1;
    if (aHit !== bHit) return aHit - bHit;
    return String(a.field || "").localeCompare(String(b.field || ""));
  });

  const fieldRows = fields.length
    ? fields.map((entry) => {
      const fieldName = String(entry.field || "");
      const isHit = highlight.has(fieldName.toLowerCase());
      return `<tr class="${isHit ? "is-source" : ""}">
        <th scope="row">${escapeHtml(fieldName)}</th>
        <td>${escapeHtml(entry.value || "—")}</td>
      </tr>`;
    }).join("")
    : `<tr><td colspan="2" class="empty">No field details for this row.</td></tr>`;

  els.sourceModalBody.innerHTML = `
    <div class="field-table-wrap">
      <table class="field-table">
        <thead>
          <tr><th>Field</th><th>Value</th></tr>
        </thead>
        <tbody>${fieldRows}</tbody>
      </table>
    </div>
  `;

  els.sourceModal.classList.remove("hidden");
  els.sourceModal.setAttribute("aria-hidden", "false");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeAttr(value) {
  return escapeHtml(value).replaceAll("'", "&#39;");
}

async function api(url, options) {
  const response = await fetch(url, options);
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await response.json() : null;
  if (!response.ok) {
    throw new Error((data && data.error) || `Request failed (${response.status})`);
  }
  return data;
}

async function loadBootstrap() {
  setBusy(true, "Loading");
  try {
    const data = await api("/api/bootstrap");
    state.optionFiles = data.option_files || [];
    state.jsonFiles = data.json_files || [];
    state.attributes = data.attributes || [];
    state.selectedOptionFile = data.selected_option_file || "";
    fillSelect(els.optionFileSelect, state.optionFiles, "Select option list");
    fillSelect(els.jsonFileSelect, state.jsonFiles, "Select JSON file");
    els.optionFileSelect.value = state.selectedOptionFile;
    renderAttributes();
    renderBrands();
    setStatus("Ready");
  } catch (err) {
    showAlert(err.message);
    setStatus("Error");
  } finally {
    setBusy(false, "Ready");
  }
}

async function loadAttributes(fileName) {
  state.selectedOptionFile = fileName;
  state.selectedAttributes.clear();
  if (!fileName) {
    state.attributes = [];
    renderAttributes();
    return;
  }
  setBusy(true, "Loading attributes");
  try {
    const data = await api(`/api/attributes?file=${encodeURIComponent(fileName)}`);
    state.attributes = data.attributes || [];
    renderAttributes();
    setStatus("Ready");
  } catch (err) {
    showAlert(err.message);
  } finally {
    setBusy(false, "Ready");
  }
}

async function loadBrands(fileName) {
  state.selectedJson = fileName;
  state.selectedBrands.clear();
  state.resultId = "";
  renderResults(null);
  updateActionState();
  if (!fileName) {
    state.brands = [];
    renderBrands();
    return;
  }
  setBusy(true, "Reading JSON");
  try {
    const data = await api(`/api/json-files/${encodeURIComponent(fileName)}/brands`);
    state.brands = data.brands || [];
    els.brandSummary.dataset.base = `${data.brand_count} brands · ${data.item_count.toLocaleString()} items`;
    els.brandSummary.textContent = els.brandSummary.dataset.base;
    renderBrands();
    setStatus("File loaded");
  } catch (err) {
    state.brands = [];
    renderBrands();
    showAlert(err.message);
    setStatus("Error");
  } finally {
    setBusy(false);
    updateActionState();
  }
}

async function uploadFile(file) {
  const maxBytes = 1024 * 1024 * 1024;
  if (file.size > maxBytes) {
    showAlert(`JSON file is too large (${(file.size / (1024 * 1024)).toFixed(1)} MB). Max is 1024 MB.`);
    setStatus("Error");
    return;
  }
  const form = new FormData();
  form.append("file", file);
  setBusy(true, "Uploading");
  try {
    const data = await api("/api/json-files/upload", { method: "POST", body: form });
    state.jsonFiles = data.files || [];
    fillSelect(els.jsonFileSelect, state.jsonFiles, "Select JSON file");
    els.jsonFileSelect.value = data.file;
    showAlert(`Uploaded ${data.file}. It is now available in the file dropdown.`, "success");
    await loadBrands(data.file);
  } catch (err) {
    showAlert(err.message);
    setBusy(false, "Error");
  }
}

async function removeSelectedFile() {
  if (!state.selectedJson) {
    showAlert("Select a file to remove.");
    return;
  }
  if (!window.confirm(`Remove ${state.selectedJson} from the JSON folder?`)) {
    return;
  }
  setBusy(true, "Removing");
  try {
    const data = await api(`/api/json-files/${encodeURIComponent(state.selectedJson)}`, { method: "DELETE" });
    state.jsonFiles = data.files || [];
    fillSelect(els.jsonFileSelect, state.jsonFiles, "Select JSON file");
    state.selectedJson = "";
    state.brands = [];
    state.selectedBrands.clear();
    state.resultId = "";
    els.jsonFileSelect.value = "";
    renderBrands();
    renderResults(null);
    showAlert("Selected file removed.", "success");
    setStatus("Ready");
  } catch (err) {
    showAlert(err.message);
    setStatus("Error");
  } finally {
    setBusy(false);
    updateActionState();
  }
}

function validateExecute() {
  if (!state.selectedAttributes.size) {
    return "Select at least one attribute from the left panel.";
  }
  if (!state.selectedJson) {
    return "Select one JSON file from the dropdown.";
  }
  if (!state.selectedBrands.size) {
    return "Select at least one brand from the brand listing.";
  }
  return "";
}

async function executeReport() {
  clearAlert();
  const error = validateExecute();
  if (error) {
    showAlert(error);
    return;
  }
  setBusy(true, "Extracting selected attributes...");
  try {
    const payload = await api("/api/extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        json_file: state.selectedJson,
        option_file: state.selectedOptionFile,
        attributes: Array.from(state.selectedAttributes),
        brands: Array.from(state.selectedBrands),
      }),
    });
    state.resultId = payload.result_id;
    renderBrands();
    renderResults(payload);
    showAlert("Extraction completed.", "success");
    setStatus("Results ready");
  } catch (err) {
    showAlert(err.message);
    setStatus("Error");
  } finally {
    setBusy(false);
    updateActionState();
  }
}

function exportResults() {
  if (!state.resultId) {
    showAlert("Run Execute before exporting results.");
    return;
  }
  window.location.href = `/api/export?result_id=${encodeURIComponent(state.resultId)}`;
}

function exportLlmResults() {
  if (!state.resultId) {
    showAlert("Run Execute before exporting results.");
    return;
  }
  window.location.href = `/api/export-llm?result_id=${encodeURIComponent(state.resultId)}`;
}

els.optionFileSelect.addEventListener("change", () => loadAttributes(els.optionFileSelect.value));
els.attrSearchInput.addEventListener("input", renderAttributes);
els.jsonFileSelect.addEventListener("change", () => loadBrands(els.jsonFileSelect.value));
els.uploadBtn.addEventListener("click", () => els.uploadInput.click());
els.uploadInput.addEventListener("change", () => {
  const file = els.uploadInput.files && els.uploadInput.files[0];
  els.uploadInput.value = "";
  if (file) uploadFile(file);
});
els.removeBtn.addEventListener("click", removeSelectedFile);
els.executeBtn.addEventListener("click", executeReport);
els.exportBtn.addEventListener("click", exportResults);
els.exportLlmBtn.addEventListener("click", exportLlmResults);

els.attributeList.addEventListener("change", (event) => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || input.type !== "checkbox") return;
  const id = input.getAttribute("data-attr-id");
  if (!id) return;
  if (input.checked) state.selectedAttributes.add(id);
  else state.selectedAttributes.delete(id);
  els.attrSelectedMeta.textContent = `${state.selectedAttributes.size} selected`;
});

els.brandTableWrap.addEventListener("change", (event) => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || input.type !== "checkbox") return;
  const brand = input.getAttribute("data-brand");
  if (!brand) return;
  if (input.checked) state.selectedBrands.add(brand);
  else state.selectedBrands.delete(brand);
  updateBrandSummary();
});

els.brandTableWrap.addEventListener("click", (event) => {
  if (event.target instanceof HTMLInputElement) return;
  const row = event.target.closest("tbody tr.brand-row");
  if (!row) return;
  const input = row.querySelector('input[type="checkbox"][data-brand]');
  if (!(input instanceof HTMLInputElement) || input.disabled) return;
  input.checked = !input.checked;
  input.dispatchEvent(new Event("change", { bubbles: true }));
});

els.attrSelectAllBtn.addEventListener("click", () => {
  state.attributes.forEach((attr) => state.selectedAttributes.add(attr.id));
  renderAttributes();
});
els.attrSelectNoneBtn.addEventListener("click", () => {
  state.selectedAttributes.clear();
  renderAttributes();
});
els.brandSelectAllBtn.addEventListener("click", () => {
  state.brands.forEach((row) => state.selectedBrands.add(row.brand));
  renderBrands();
});
els.brandSelectNoneBtn.addEventListener("click", () => {
  state.selectedBrands.clear();
  renderBrands();
});

els.resultTableWrap.addEventListener("click", (event) => {
  const button = event.target.closest(".source-icon-btn");
  if (!button) return;
  const rowIndex = Number(button.getAttribute("data-row-index"));
  const attrId = button.getAttribute("data-attr-id");
  if (!Number.isFinite(rowIndex) || !attrId) return;
  openSourceModal(rowIndex, attrId);
});

els.sourceModalClose.addEventListener("click", closeSourceModal);
els.sourceModal.addEventListener("click", (event) => {
  if (event.target === els.sourceModal) closeSourceModal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeSourceModal();
});

loadBootstrap();
