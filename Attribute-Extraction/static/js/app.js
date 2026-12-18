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
  executeBtn: document.getElementById("executeBtn"),
  brandSummary: document.getElementById("brandSummary"),
  brandTableWrap: document.getElementById("brandTableWrap"),
  brandSelectAllBtn: document.getElementById("brandSelectAllBtn"),
  brandSelectNoneBtn: document.getElementById("brandSelectNoneBtn"),
  attrSelectAllBtn: document.getElementById("attrSelectAllBtn"),
  attrSelectNoneBtn: document.getElementById("attrSelectNoneBtn"),
  resultSummary: document.getElementById("resultSummary"),
  resultTableWrap: document.getElementById("resultTableWrap"),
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
    els.brandSummary.textContent = "Select a JSON file to list brands and item counts.";
    return;
  }
  if (!state.brands.length) {
    els.brandTableWrap.innerHTML = `<div class="empty">No items found in the selected JSON file.</div>`;
    return;
  }
  const rows = state.brands
    .map((row) => {
      const checked = state.selectedBrands.has(row.brand) ? "checked" : "";
      return `<tr>
        <td>${escapeHtml(row.brand)}</td>
        <td>${row.total_items.toLocaleString()}</td>
        <td class="check-col"><input type="checkbox" data-brand="${escapeAttr(row.brand)}" ${checked} /></td>
      </tr>`;
    })
    .join("");
  els.brandTableWrap.innerHTML = `<table>
    <thead>
      <tr>
        <th>Brand</th>
        <th>Total Items</th>
        <th class="check-col">Select</th>
      </tr>
    </thead>
    <tbody>${rows}</tbody>
  </table>`;
}

function renderResults(payload) {
  const rightPanel = document.querySelector(".right-panel");
  if (!payload) {
    rightPanel.classList.remove("has-results");
    els.resultTableWrap.innerHTML = `<div class="empty">No extraction results yet.</div>`;
    els.resultSummary.textContent = "Run Execute to generate results for the selected file, attributes, and brands.";
    return;
  }
  rightPanel.classList.add("has-results");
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
    .map((row) => {
      const cells = [row.brand, row.mpn, row.category];
      payload.attributes.forEach((attr) => {
        cells.push(row.attributes[attr.id] || "");
        cells.push((row.sources && row.sources[attr.id]) || "");
      });
      return `<tr>${cells.map((cell) => {
        const text = escapeHtml(cell);
        return cell ? `<td title="${text}">${text}</td>` : `<td class="result-empty">—</td>`;
      }).join("")}</tr>`;
    })
    .join("");
  els.resultTableWrap.innerHTML = `<table>
    <thead><tr>${headers.map((h) => `<th>${escapeHtml(h)}</th>`).join("")}</tr></thead>
    <tbody>${body || `<tr><td colspan="${headers.length}" class="empty">No matching items.</td></tr>`}</tbody>
  </table>`;
  els.resultTableWrap.scrollTop = 0;
  els.resultTableWrap.scrollLeft = 0;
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
    renderBrands();
    els.brandSummary.textContent = `${data.brand_count} brand(s), ${data.item_count.toLocaleString()} item(s) in ${data.file}.`;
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

loadBootstrap();
