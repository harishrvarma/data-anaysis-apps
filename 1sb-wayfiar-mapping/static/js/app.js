(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const RIGHT_OPTIONS_PAGE_SIZE = 50;
  const ALL_CATEGORIES_ID = "__all__";

  const STATUS_FILTER_OPTIONS = [
    { value: "normal", label: "Pending" },
    { value: "mapped", label: "Mapped" },
    { value: "rejected", label: "Rejected" },
  ];

  const YES_NO_FILTER_OPTIONS = [
    { value: "", label: "All" },
    { value: "Yes", label: "Yes" },
    { value: "No", label: "No" },
  ];

  const GLOBAL_ACTION_OPTIONS = [
    { value: "map", label: "Map" },
    { value: "unmap", label: "Unmap/Clear" },
    { value: "reject", label: "Reject" },
  ];

  const state = {
    categories: [],
    allCategories: null,
    patternTypes: [],
    selectedPatternTypes: [],
    draftPatternTypes: [],
    selectedCategoryLinkAttr: "",
    selectedLayerNavigation: "",
    displayFormat: "default",
    selectedGlobalActions: new Set(["reject"]),
    pendingGlobalOps: [],
    selectedSbId: "",
    selectedSbName: "",
    selectedWfIds: [],
    draftWfIds: [],
    wfUrl: "",
    mappedWfItems: [],
    sbMeta: {},
    wfMeta: {},
    rows: [],
    isSaved: false,
    updatedAt: null,
    saveInFlight: false,
    pendingAutoSave: false,
    settingsSaveTimerId: null,
    settingsSaveInFlight: false,
    pendingSettingsSave: false,
    filterQuery: "",
    selectedStatusFilters: new Set(),
    leftSearchQuery: "",
    expandedLeftCatId: "",
    selectedOptionSide: "",
    selectedOptionAttrId: "",
    rightOptionFilter: "",
    rightOptionRenderLimit: RIGHT_OPTIONS_PAGE_SIZE,
    sbOptionsCache: {},
    sbOptionsLoadingId: "",
    selectedLinkSbId: "",
    selectedLinkWfIds: new Set(),
    suggestOnSbSelect: true,
    lastRenderSelectedSbId: "",
    lastSuggestFilterActive: false,
    compare: {
      open: false,
      sbCategoryId: "",
      wfCategoryIds: [],
      sbAttrId: "",
      sbAttrName: "",
      candidates: [],
      selectedWfIds: new Set(),
      searchQuery: "",
      matchExists: "",
      sampleSeed: 0,
      displayLimit: RIGHT_OPTIONS_PAGE_SIZE,
      totalSbOptions: 0,
      totalMatchingOptions: 0,
      isSampled: false,
      rows: [],
      activeColumns: [],
      searchTimerId: null,
      requestSeq: 0,
      exporting: false,
    },
    drag: null,
    dragClientY: null,
    scrollRafId: null,
    pendingConfirmAction: null,
  };

  const els = {
    automapBtn: document.getElementById("automapBtn"),
    syncBtn: document.getElementById("syncBtn"),
    resetBtn: document.getElementById("resetBtn"),
    attrFilterInput: document.getElementById("attrFilterInput"),
    clearFilterBtn: document.getElementById("clearFilterBtn"),
    statusCombo: document.getElementById("statusCombo"),
    statusTrigger: document.getElementById("statusTrigger"),
    statusTriggerText: document.getElementById("statusTriggerText"),
    statusDropdown: document.getElementById("statusDropdown"),
    statusClearBtn: document.getElementById("statusClearBtn"),
    statusOptionList: document.getElementById("statusOptionList"),
    displayFormatToggle: document.getElementById("displayFormatToggle"),
    globalActionCombo: document.getElementById("globalActionCombo"),
    globalActionTrigger: document.getElementById("globalActionTrigger"),
    globalActionTriggerText: document.getElementById("globalActionTriggerText"),
    globalActionDropdown: document.getElementById("globalActionDropdown"),
    globalActionSelectAllBtn: document.getElementById("globalActionSelectAllBtn"),
    globalActionClearBtn: document.getElementById("globalActionClearBtn"),
    globalActionOptionList: document.getElementById("globalActionOptionList"),
    linkSelectedBtn: document.getElementById("linkSelectedBtn"),
    unmapSelectedBtn: document.getElementById("unmapSelectedBtn"),
    compareSelectedBtn: document.getElementById("compareSelectedBtn"),
    savedMeta: document.getElementById("savedMeta"),
    ptCombo: document.getElementById("ptCombo"),
    ptTrigger: document.getElementById("ptTrigger"),
    ptTriggerText: document.getElementById("ptTriggerText"),
    ptDropdown: document.getElementById("ptDropdown"),
    ptSelectAllBtn: document.getElementById("ptSelectAllBtn"),
    ptOptionOnlyBtn: document.getElementById("ptOptionOnlyBtn"),
    ptApplyBtn: document.getElementById("ptApplyBtn"),
    ptOptionList: document.getElementById("ptOptionList"),
    linkAttrCombo: document.getElementById("linkAttrCombo"),
    linkAttrTrigger: document.getElementById("linkAttrTrigger"),
    linkAttrTriggerText: document.getElementById("linkAttrTriggerText"),
    linkAttrDropdown: document.getElementById("linkAttrDropdown"),
    linkAttrOptionList: document.getElementById("linkAttrOptionList"),
    layerNavCombo: document.getElementById("layerNavCombo"),
    layerNavTrigger: document.getElementById("layerNavTrigger"),
    layerNavTriggerText: document.getElementById("layerNavTriggerText"),
    layerNavDropdown: document.getElementById("layerNavDropdown"),
    layerNavOptionList: document.getElementById("layerNavOptionList"),
    leftCatCountBadge: document.getElementById("leftCatCountBadge"),
    leftCatSearchInput: document.getElementById("leftCatSearchInput"),
    leftCategoryList: document.getElementById("leftCategoryList"),
    sbTotalCount: document.getElementById("sbTotalCount"),
    sbSuggestToggleBtn: document.getElementById("sbSuggestToggleBtn"),
    sbMappedCount: document.getElementById("sbMappedCount"),
    sbRejectedCount: document.getElementById("sbRejectedCount"),
    sbPendingCount: document.getElementById("sbPendingCount"),
    wfTotalCount: document.getElementById("wfTotalCount"),
    wfMappedCount: document.getElementById("wfMappedCount"),
    wfRejectedCount: document.getElementById("wfRejectedCount"),
    wfPendingCount: document.getElementById("wfPendingCount"),
    wfExtLink: document.getElementById("wfExtLink"),
    sbCombo: document.getElementById("sbCombo"),
    sbTrigger: document.getElementById("sbTrigger"),
    sbTriggerText: document.getElementById("sbTriggerText"),
    sbDropdown: document.getElementById("sbDropdown"),
    sbSearchInput: document.getElementById("sbSearchInput"),
    sbOptionList: document.getElementById("sbOptionList"),
    wfCombo: document.getElementById("wfCombo"),
    wfTrigger: document.getElementById("wfTrigger"),
    wfTriggerText: document.getElementById("wfTriggerText"),
    wfDropdown: document.getElementById("wfDropdown"),
    wfSearchInput: document.getElementById("wfSearchInput"),
    wfSelectAllBtn: document.getElementById("wfSelectAllBtn"),
    wfClearAllBtn: document.getElementById("wfClearAllBtn"),
    wfApplyBtn: document.getElementById("wfApplyBtn"),
    wfOptionList: document.getElementById("wfOptionList"),
    gridHeader: document.getElementById("gridHeader"),
    gridBody: document.getElementById("gridBody"),
    gridEmptyState: document.getElementById("gridEmptyState"),
    sbGridPane: document.getElementById("sbGridPane"),
    wfGridPane: document.getElementById("wfGridPane"),
    rightPanelTitle: document.getElementById("rightPanelTitle"),
    rightClearBtn: document.getElementById("rightClearBtn"),
    rightSubtitle: document.getElementById("rightSubtitle"),
    rightOptionsBody: document.getElementById("rightOptionsBody"),
    confirmModal: document.getElementById("confirmModal"),
    modalTitle: document.getElementById("modalTitle"),
    modalMessage: document.getElementById("modalMessage"),
    modalCancelBtn: document.getElementById("modalCancelBtn"),
    modalConfirmBtn: document.getElementById("modalConfirmBtn"),
    compareModal: document.getElementById("compareModal"),
    compareModalTitle: document.getElementById("compareModalTitle"),
    compareModalSubtitle: document.getElementById("compareModalSubtitle"),
    compareCloseBtn: document.getElementById("compareCloseBtn"),
    compareSearchInput: document.getElementById("compareSearchInput"),
    compareClearSearchBtn: document.getElementById("compareClearSearchBtn"),
    compareWfCombo: document.getElementById("compareWfCombo"),
    compareWfTrigger: document.getElementById("compareWfTrigger"),
    compareWfTriggerText: document.getElementById("compareWfTriggerText"),
    compareWfDropdown: document.getElementById("compareWfDropdown"),
    compareWfSelectAllBtn: document.getElementById("compareWfSelectAllBtn"),
    compareWfClearBtn: document.getElementById("compareWfClearBtn"),
    compareWfOptionList: document.getElementById("compareWfOptionList"),
    compareMatchCombo: document.getElementById("compareMatchCombo"),
    compareMatchTrigger: document.getElementById("compareMatchTrigger"),
    compareMatchTriggerText: document.getElementById("compareMatchTriggerText"),
    compareMatchDropdown: document.getElementById("compareMatchDropdown"),
    compareMatchOptionList: document.getElementById("compareMatchOptionList"),
    compareCountMeta: document.getElementById("compareCountMeta"),
    compareExportBtn: document.getElementById("compareExportBtn"),
    compareTable: document.getElementById("compareTable"),
    compareTableHead: document.getElementById("compareTableHead"),
    compareTableBody: document.getElementById("compareTableBody"),
    compareEmptyState: document.getElementById("compareEmptyState"),
    toastContainer: document.getElementById("toastContainer"),
  };

  function createSvgIcon(paths, viewBox) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", viewBox || "0 0 24 24");
    svg.setAttribute("width", "15");
    svg.setAttribute("height", "15");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");

    for (const def of paths) {
      if (def.type === "circle") {
        const c = document.createElementNS(SVG_NS, "circle");
        c.setAttribute("cx", String(def.cx));
        c.setAttribute("cy", String(def.cy));
        c.setAttribute("r", String(def.r));
        c.setAttribute("fill", "currentColor");
        c.setAttribute("stroke", "none");
        svg.appendChild(c);
      } else {
        const p = document.createElementNS(SVG_NS, "path");
        p.setAttribute("d", def.d);
        svg.appendChild(p);
      }
    }
    return svg;
  }

  function createDragIcon() {
    return createSvgIcon([
      { type: "circle", cx: 9, cy: 6, r: 1.4 },
      { type: "circle", cx: 15, cy: 6, r: 1.4 },
      { type: "circle", cx: 9, cy: 12, r: 1.4 },
      { type: "circle", cx: 15, cy: 12, r: 1.4 },
      { type: "circle", cx: 9, cy: 18, r: 1.4 },
      { type: "circle", cx: 15, cy: 18, r: 1.4 },
    ]);
  }

  function createCloseIcon() {
    return createSvgIcon([
      { d: "M18 6L6 18" },
      { d: "M6 6l12 12" },
    ]);
  }

  function createClearIcon() {
    return createSvgIcon([
      { d: "M3 12a9 9 0 1 0 3-6.7L3 8" },
      { d: "M3 3v5h5" },
    ]);
  }

  function showToast(message, variant) {
    const toast = document.createElement("div");
    toast.className = "toast" + (variant ? " toast-" + variant : "");
    toast.textContent = message;
    els.toastContainer.appendChild(toast);
    window.setTimeout(function () {
      toast.remove();
    }, 3200);
  }

  function openConfirmModal(title, message, onConfirm) {
    els.modalTitle.textContent = title;
    els.modalMessage.textContent = message;
    state.pendingConfirmAction = onConfirm;
    els.confirmModal.classList.remove("hidden");
  }

  function closeConfirmModal() {
    state.pendingConfirmAction = null;
    els.confirmModal.classList.add("hidden");
  }

  function saveChangesImmediately() {
    if (state.selectedSbId && state.selectedWfIds.length > 0) {
      triggerAutoSave();
    }
  }

  function arraysEqual(a, b) {
    if (a.length !== b.length) return false;
    for (let i = 0; i < a.length; i += 1) {
      if (a[i] !== b[i]) return false;
    }
    return true;
  }

  function syncUrlParams() {
    const url = new URL(window.location.href);
    if (state.selectedSbId) {
      url.searchParams.set("category", state.selectedSbId);
    } else {
      url.searchParams.delete("category");
    }

    const allSelected =
      state.mappedWfItems.length > 0 &&
      state.selectedWfIds.length === state.mappedWfItems.length;

    url.searchParams.delete("wayfair");
    if (state.selectedWfIds.length > 0 && !allSelected) {
      for (const wfId of state.selectedWfIds) {
        url.searchParams.append("wayfair", wfId);
      }
    }

    url.searchParams.delete("autosave");

    const isDefaultPt =
      state.patternTypes.length > 0 &&
      state.selectedPatternTypes.length === state.patternTypes.length;
    if (!isDefaultPt && state.selectedPatternTypes.length > 0) {
      url.searchParams.set("pattern_type", state.selectedPatternTypes.join(","));
    } else {
      url.searchParams.delete("pattern_type");
    }

    if (state.selectedCategoryLinkAttr) {
      url.searchParams.set("category_attribute_mapped", state.selectedCategoryLinkAttr);
    } else {
      url.searchParams.delete("category_attribute_mapped");
    }

    if (state.selectedLayerNavigation) {
      url.searchParams.set("layer_navigation", state.selectedLayerNavigation);
    } else {
      url.searchParams.delete("layer_navigation");
    }

    if (state.displayFormat !== "default") {
      url.searchParams.set("display_format", state.displayFormat);
    } else {
      url.searchParams.delete("display_format");
    }

    const activeGlobals = GLOBAL_ACTION_OPTIONS
      .filter(function (o) { return state.selectedGlobalActions.has(o.value); })
      .map(function (o) { return o.value; });
    if (activeGlobals.length === 1 && activeGlobals[0] === "reject") {
      url.searchParams.delete("global_actions");
    } else {
      url.searchParams.set("global_actions", activeGlobals.length > 0 ? activeGlobals.join(",") : "none");
    }
    url.searchParams.delete("reject_globally");

    if (state.filterQuery && state.filterQuery.trim().length > 0) {
      url.searchParams.set("find", state.filterQuery);
    } else {
      url.searchParams.delete("find");
    }

    if (hasActiveStatusFilter()) {
      url.searchParams.set("status", Array.from(state.selectedStatusFilters).join(","));
    } else {
      url.searchParams.delete("status");
    }

    window.history.replaceState(null, "", url.toString());
  }

  async function executeSettingsSave() {
    if (state.settingsSaveInFlight) {
      state.pendingSettingsSave = true;
      return;
    }
    state.settingsSaveInFlight = true;
    const payload = {
      selectedSbId: state.selectedSbId || "",
      selectedWfIds: Array.isArray(state.selectedWfIds) ? state.selectedWfIds : [],
      selectedPatternTypes: Array.isArray(state.selectedPatternTypes) ? state.selectedPatternTypes : [],
      selectedCategoryLinkAttr: state.selectedCategoryLinkAttr || "",
      selectedLayerNavigation: state.selectedLayerNavigation || "",
      displayFormat: state.displayFormat === "mapped_pair" ? "mapped_pair" : "default",
      suggestOnSbSelect: Boolean(state.suggestOnSbSelect),
      selectedGlobalActions: Array.from(state.selectedGlobalActions),
      rejectGlobally: isGlobalActionEnabled("reject"),
      filterQuery: state.filterQuery || "",
      selectedStatusFilters: Array.from(state.selectedStatusFilters),
      leftSearchRaw: els.leftCatSearchInput ? els.leftCatSearchInput.value : "",
      expandedLeftCatId: state.expandedLeftCatId || "",
      selectedOptionSide: state.selectedOptionSide || "",
      selectedOptionAttrId: state.selectedOptionAttrId || "",
      rightOptionFilter: state.rightOptionFilter || "",
    };

    try {
      await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    } catch (_err) {
      // Non-fatal; UI stays responsive
    } finally {
      state.settingsSaveInFlight = false;
      if (state.pendingSettingsSave) {
        state.pendingSettingsSave = false;
        executeSettingsSave();
      }
    }
  }

  function saveUserSettings(immediate) {
    if (state.settingsSaveTimerId !== null) {
      window.clearTimeout(state.settingsSaveTimerId);
      state.settingsSaveTimerId = null;
    }
    if (immediate === false) {
      state.settingsSaveTimerId = window.setTimeout(function () {
        state.settingsSaveTimerId = null;
        executeSettingsSave();
      }, 180);
      return;
    }
    executeSettingsSave();
  }

  async function fetchUserSettings() {
    try {
      const res = await fetch("/api/settings");
      if (!res.ok) return {};
      const parsed = await res.json();
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch (_err) {
      return {};
    }
  }

  function reindexAndTrimRows() {
    state.rows = state.rows.filter(function (row) {
      return row["1sb"] !== null || row.wayfair !== null;
    });
    state.rows.forEach(function (row, idx) {
      row.position = idx;
    });
  }

  function compactUnmappedColumns() {
    const unmappedIndices = [];
    const sbCells = [];
    const wfCells = [];

    for (let i = 0; i < state.rows.length; i += 1) {
      const r = state.rows[i];
      if (r.is_mapped) continue;
      unmappedIndices.push(i);
      if (r["1sb"] !== null) {
        sbCells.push(r["1sb"]);
        r["1sb"] = null;
      }
      if (r.wayfair !== null) {
        wfCells.push(r.wayfair);
        r.wayfair = null;
      }
    }

    const needed = Math.max(sbCells.length, wfCells.length);
    while (unmappedIndices.length < needed) {
      unmappedIndices.push(state.rows.length);
      state.rows.push({
        position: state.rows.length,
        "1sb": null,
        wayfair: null,
        is_mapped: false,
        mapped_1sb_id: null,
        mapped_1sb: null,
      });
    }

    for (let k = 0; k < sbCells.length; k += 1) {
      state.rows[unmappedIndices[k]]["1sb"] = sbCells[k];
    }
    for (let k = 0; k < wfCells.length; k += 1) {
      state.rows[unmappedIndices[k]].wayfair = wfCells[k];
    }

    reindexAndTrimRows();
  }

  function updateStats() {
    let sbTotal = 0;
    let sbMapped = 0;
    let sbRejected = 0;
    let sbPending = 0;
    let wfTotal = 0;
    let wfMapped = 0;
    let wfRejected = 0;
    let wfPending = 0;

    for (const row of state.rows) {
      if (row["1sb"]) {
        sbTotal += 1;
        if (row["1sb"].status === "mapped") sbMapped += 1;
        else if (row["1sb"].status === "rejected") sbRejected += 1;
        else sbPending += 1;
      }
      if (row.wayfair) {
        wfTotal += 1;
        if (row.wayfair.status === "mapped") wfMapped += 1;
        else if (row.wayfair.status === "rejected") wfRejected += 1;
        else wfPending += 1;
      }
    }

    els.sbTotalCount.textContent = "Total: " + sbTotal;
    els.sbMappedCount.textContent = "Mapped: " + sbMapped;
    els.sbRejectedCount.textContent = "Rejected: " + sbRejected;
    els.sbPendingCount.textContent = "Pending: " + sbPending;

    els.wfTotalCount.textContent = "Total: " + wfTotal;
    els.wfMappedCount.textContent = "Mapped: " + wfMapped;
    els.wfRejectedCount.textContent = "Rejected: " + wfRejected;
    els.wfPendingCount.textContent = "Pending: " + wfPending;
  }

  function updateSavedMetaDisplay() {
    if (!state.selectedSbId) {
      els.savedMeta.textContent = "";
      els.resetBtn.disabled = true;
      return;
    }
    if (state.isSaved) {
      if (state.updatedAt) {
        const parsed = new Date(state.updatedAt);
        const formatted = Number.isNaN(parsed.getTime()) ? state.updatedAt : parsed.toLocaleString();
        els.savedMeta.textContent = "Saved: " + formatted;
      } else {
        els.savedMeta.textContent = "Saved changes present";
      }
      els.resetBtn.disabled = false;
    } else {
      els.savedMeta.textContent = state.selectedSbId === ALL_CATEGORIES_ID
        ? "Combined view across all linked categories"
        : "Not yet saved for selection";
      els.resetBtn.disabled = true;
    }
  }

  function updateWfLink() {
    if (state.selectedWfIds.length === 1 && state.wfUrl && state.wfUrl.startsWith("https://")) {
      els.wfExtLink.setAttribute("href", state.wfUrl);
      els.wfExtLink.classList.remove("hidden");
    } else {
      els.wfExtLink.removeAttribute("href");
      els.wfExtLink.classList.add("hidden");
    }
  }

  function updateWfTriggerLabel() {
    const total = state.mappedWfItems.length;
    const count = state.selectedWfIds.length;
    if (total === 0) {
      els.wfTrigger.disabled = true;
      els.wfTriggerText.textContent = "No mapped Wayfair category";
      els.wfTrigger.title = "";
      return;
    }
    const selectedNames = state.selectedWfIds.map(function (id) {
      const found = state.mappedWfItems.find(function (w) { return w.id === id; });
      return found ? found.name : id;
    });
    els.wfTrigger.disabled = false;
    if (count === 1) {
      els.wfTriggerText.textContent = selectedNames[0];
    } else if (count === total) {
      els.wfTriggerText.textContent = "All " + total + " Wayfair categories";
    } else {
      els.wfTriggerText.textContent = count + " of " + total + " Wayfair categories";
    }
    els.wfTrigger.title = selectedNames.join(", ");
  }

  function switchCategoryWithGuard(sbCategoryId, wfCategoryIdsList) {
    state.expandedLeftCatId = sbCategoryId;
    loadMappingData(sbCategoryId, wfCategoryIdsList);
  }

  function findSbCategoryObj(catId) {
    if (!catId) return null;
    if (catId === ALL_CATEGORIES_ID || catId.toLowerCase() === "all categories") {
      return state.allCategories;
    }
    return state.categories.find(function (c) {
      return c.category_id === catId || c.category === catId;
    }) || null;
  }

  function renderLeftPanel() {
    const prevScrollTop = els.leftCategoryList.scrollTop;
    const query = state.leftSearchQuery;
    els.leftCategoryList.replaceChildren();

    const showAllEntry =
      state.allCategories &&
      (!query || state.allCategories.category.toLowerCase().includes(query));

    const filtered = state.categories.filter(function (cat) {
      return !query || cat.category.toLowerCase().includes(query);
    });

    els.leftCatCountBadge.textContent = String(filtered.length);

    if (!showAllEntry && filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "panel-empty";
      empty.textContent = "No matching 1SB categories";
      els.leftCategoryList.appendChild(empty);
      return;
    }

    function buildLeftCategoryItem(cat, isAllEntry) {
      const isSelected = cat.category_id === state.selectedSbId;
      const isExpanded = state.expandedLeftCatId === cat.category_id;
      const maxWf = cat.wayfair_categories.length;

      const item = document.createElement("div");
      item.className =
        "left-cat-item" +
        (isAllEntry ? " all-categories-item" : "") +
        (isSelected ? " selected" : "") +
        (isExpanded ? " expanded" : "");

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "left-cat-btn";
      btn.title = isAllEntry
        ? "All Categories (Combined 1SB & mapped Wayfair attributes)"
        : cat.category + " (ID: " + cat.category_id + ")";

      const topRow = document.createElement("div");
      topRow.className = "left-cat-top";

      const chev = document.createElement("span");
      chev.className = "left-chevron";
      chev.textContent = isExpanded ? "▾" : "▸";

      const nameSpan = document.createElement("span");
      nameSpan.className = "left-cat-name";
      nameSpan.textContent = cat.category;

      topRow.appendChild(chev);
      topRow.appendChild(nameSpan);

      const badges = document.createElement("div");
      badges.className = "left-cat-badges";

      const attrsList = cat.attributes || [];
      const mappedAttrCount = attrsList.filter(function (a) {
        return (a.mapped_count || 0) > 0;
      }).length;

      const attrBadge = document.createElement("span");
      attrBadge.className = "left-mini-badge" + (mappedAttrCount > 0 ? " mapped" : "");
      attrBadge.textContent = mappedAttrCount + "/" + cat.attribute_count;
      attrBadge.title = mappedAttrCount + " of " + cat.attribute_count + " 1SB attributes mapped to at least 1 Wayfair attribute";

      const wfBadge = document.createElement("span");
      wfBadge.className = "left-mini-badge wf";
      wfBadge.textContent = maxWf + " WF";
      wfBadge.title = maxWf + " mapped Wayfair categories";

      badges.appendChild(attrBadge);
      badges.appendChild(wfBadge);

      btn.appendChild(topRow);
      btn.appendChild(badges);

      btn.addEventListener("click", function () {
        if (cat.category_id === state.selectedSbId) {
          state.expandedLeftCatId = isExpanded ? "" : cat.category_id;
          saveUserSettings();
          renderLeftPanel();
          return;
        }
        switchCategoryWithGuard(cat.category_id, null);
      });

      item.appendChild(btn);

      if (isExpanded) {
        const ul = document.createElement("ul");
        ul.className = "left-attr-list";
        for (const attr of attrsList) {
          const mappedCount = Math.min(attr.mapped_count || 0, maxWf);
          let colorClass = "left-attr-none";
          if (maxWf > 0 && mappedCount === maxWf) {
            colorClass = "left-attr-full";
          } else if (mappedCount > 0) {
            colorClass = "left-attr-partial";
          }

          const li = document.createElement("li");
          li.className = "left-attr-row " + colorClass;
          li.title = attr.name + " (ID: " + attr.id + " · " + mappedCount + " of " + maxWf + " Wayfair categories mapped)";

          const aName = document.createElement("span");
          aName.className = "left-attr-name";
          aName.textContent = attr.name;

          const aCount = document.createElement("span");
          aCount.className = "left-attr-count";
          aCount.textContent = mappedCount + "/" + maxWf;

          li.appendChild(aName);
          li.appendChild(aCount);
          ul.appendChild(li);
        }
        item.appendChild(ul);
      }
      return item;
    }

    const fragment = document.createDocumentFragment();
    if (showAllEntry) {
      fragment.appendChild(buildLeftCategoryItem(state.allCategories, true));
    }
    for (const cat of filtered) {
      fragment.appendChild(buildLeftCategoryItem(cat, false));
    }

    els.leftCategoryList.appendChild(fragment);
    els.leftCategoryList.scrollTop = prevScrollTop;
  }

  async function load1sbAttributeOptions(attrId) {
    if (!attrId || state.sbOptionsLoadingId === attrId) {
      return;
    }
    state.sbOptionsLoadingId = attrId;
    try {
      const res = await fetch("/api/1sb-options?attribute_id=" + encodeURIComponent(attrId));
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || "Failed to load 1SB options.", "error");
        return;
      }
      state.sbOptionsCache[attrId] = Array.isArray(data.options) ? data.options : [];
    } catch (_err) {
      showToast("Network error loading 1SB options.", "error");
    } finally {
      if (state.sbOptionsLoadingId === attrId) {
        state.sbOptionsLoadingId = "";
      }
      if (state.selectedOptionSide === "1sb" && state.selectedOptionAttrId === attrId) {
        renderRightPanel();
      }
    }
  }

  function renderRightPanel() {
    els.rightOptionsBody.replaceChildren();

    const attrId = state.selectedOptionAttrId;
    let side = state.selectedOptionSide;
    if (attrId && !side) {
      side = state.wfMeta[attrId] ? "wayfair" : (state.sbMeta[attrId] ? "1sb" : "");
    }

    const sbMeta = side === "1sb" && attrId ? state.sbMeta[attrId] : null;
    const wfMeta = side === "wayfair" && attrId ? state.wfMeta[attrId] : null;
    const isSbValid = Boolean(sbMeta && (sbMeta.options_count || 0) > 0);
    const isWfValid = Boolean(wfMeta);

    if (!isSbValid && !isWfValid) {
      if (els.rightPanelTitle) {
        els.rightPanelTitle.textContent = "Attribute Options";
      }
      els.rightClearBtn.classList.add("hidden");
      els.rightSubtitle.textContent = "No attribute selected";
      const empty = document.createElement("div");
      empty.className = "panel-empty";
      empty.textContent = "Click an option count badge (e.g. 12 opts) on any 1SB or Wayfair attribute to inspect its options here.";
      els.rightOptionsBody.appendChild(empty);
      return;
    }

    els.rightClearBtn.classList.remove("hidden");

    let allOptions = [];
    if (isSbValid) {
      if (els.rightPanelTitle) {
        els.rightPanelTitle.textContent = "1SB Options";
      }
      els.rightSubtitle.textContent = (state.selectedSbName || state.selectedSbId) + " · " + sbMeta.name;
      if (!Object.prototype.hasOwnProperty.call(state.sbOptionsCache, attrId)) {
        const loading = document.createElement("div");
        loading.className = "panel-empty";
        loading.textContent = "Loading 1SB options...";
        els.rightOptionsBody.appendChild(loading);
        load1sbAttributeOptions(attrId);
        return;
      }
      allOptions = state.sbOptionsCache[attrId];
    } else {
      if (els.rightPanelTitle) {
        els.rightPanelTitle.textContent = "Wayfair Options";
      }
      const scopeText =
        state.selectedWfIds.length === 1
          ? ((state.mappedWfItems.find(function (w) { return w.id === state.selectedWfIds[0]; }) || {}).name || state.selectedWfIds[0])
          : state.selectedWfIds.length + " Wayfair categories";
      els.rightSubtitle.textContent = scopeText + " · " + wfMeta.name;
      allOptions = Array.isArray(wfMeta.options) ? wfMeta.options : [];
    }

    if (allOptions.length === 0) {
      const noOpts = document.createElement("div");
      noOpts.className = "panel-empty";
      noOpts.textContent = "No individual options listed for this attribute.";
      els.rightOptionsBody.appendChild(noOpts);
      return;
    }

    if (allOptions.length > 6) {
      const filterInput = document.createElement("input");
      filterInput.type = "text";
      filterInput.className = "panel-search-input";
      filterInput.placeholder = "Filter options...";
      filterInput.value = state.rightOptionFilter;
      filterInput.addEventListener("input", function () {
        state.rightOptionFilter = filterInput.value.trim().toLowerCase();
        state.rightOptionRenderLimit = RIGHT_OPTIONS_PAGE_SIZE;
        saveUserSettings(false);
        renderRightOptionGroups(allOptions);
      });
      els.rightOptionsBody.appendChild(filterInput);
    }

    const groupsHost = document.createElement("div");
    groupsHost.id = "rightOptionGroupsHost";
    els.rightOptionsBody.appendChild(groupsHost);
    renderRightOptionGroups(allOptions);
  }

  function renderRightOptionGroups(allOptions) {
    const host = document.getElementById("rightOptionGroupsHost");
    if (!host) return;
    host.replaceChildren();

    const q = state.rightOptionFilter;
    const filtered = allOptions.filter(function (opt) {
      const val = typeof opt === "string" ? opt : (opt.value || "");
      return !q || val.toLowerCase().includes(q);
    });

    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "panel-empty";
      empty.textContent = "No matching options.";
      host.appendChild(empty);
      return;
    }

    const limit = state.rightOptionRenderLimit || RIGHT_OPTIONS_PAGE_SIZE;
    const visibleItems = filtered.slice(0, limit);
    const groups = new Map();
    for (const opt of visibleItems) {
      const sec = (typeof opt === "object" && opt.section) ? opt.section : "Options";
      if (!groups.has(sec)) groups.set(sec, []);
      groups.get(sec).push(opt);
    }

    const totalBySection = new Map();
    if (visibleItems.length < filtered.length) {
      for (const opt of filtered) {
        const sec = (typeof opt === "object" && opt.section) ? opt.section : "Options";
        totalBySection.set(sec, (totalBySection.get(sec) || 0) + 1);
      }
    }

    for (const [secName, items] of groups.entries()) {
      const grp = document.createElement("div");
      grp.className = "opt-group";

      const hdr = document.createElement("div");
      hdr.className = "opt-group-header";
      const hdrName = document.createElement("span");
      hdrName.textContent = secName;
      const hdrCnt = document.createElement("span");
      const secTotal = totalBySection.get(secName);
      hdrCnt.textContent = secTotal && secTotal > items.length ? items.length + " / " + secTotal : String(items.length);
      hdr.appendChild(hdrName);
      hdr.appendChild(hdrCnt);
      grp.appendChild(hdr);

      const ul = document.createElement("ul");
      ul.className = "opt-items-list";
      for (const opt of items) {
        const li = document.createElement("li");
        li.className = "opt-item";

        const valSpan = document.createElement("span");
        valSpan.className = "opt-item-val";
        valSpan.textContent = typeof opt === "string" ? opt : (opt.value || "");
        if (typeof opt === "object" && Array.isArray(opt.categories) && opt.categories.length > 0) {
          valSpan.title = "In: " + opt.categories.join(", ");
        }
        li.appendChild(valSpan);

        if (typeof opt === "object" && (opt.id || opt.attribute_id !== null && opt.attribute_id !== undefined)) {
          const idSpan = document.createElement("span");
          idSpan.className = "opt-item-id";
          idSpan.textContent = opt.attribute_id !== null && opt.attribute_id !== undefined ? "#" + opt.attribute_id : opt.id;
          idSpan.title = "Option ID: " + (opt.id || opt.attribute_id);
          li.appendChild(idSpan);
        }
        ul.appendChild(li);
      }
      grp.appendChild(ul);
      host.appendChild(grp);
    }

    if (visibleItems.length < filtered.length) {
      const remaining = filtered.length - visibleItems.length;
      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "opt-load-more-btn";
      moreBtn.textContent = "Show next " + Math.min(RIGHT_OPTIONS_PAGE_SIZE, remaining) + " options (" + remaining + " remaining)";
      moreBtn.addEventListener("click", function () {
        state.rightOptionRenderLimit = limit + RIGHT_OPTIONS_PAGE_SIZE;
        renderRightOptionGroups(allOptions);
      });
      host.appendChild(moreBtn);
    }
  }

  function renderSbDropdown() {
    const query = els.sbSearchInput.value.trim().toLowerCase();
    els.sbOptionList.replaceChildren();

    const showAllEntry =
      state.allCategories &&
      (!query || state.allCategories.category.toLowerCase().includes(query));

    const filtered = state.categories.filter(function (cat) {
      return !query || cat.category.toLowerCase().includes(query);
    });

    if (!showAllEntry && filtered.length === 0) {
      const li = document.createElement("li");
      li.className = "combo-empty";
      li.textContent = "No matching 1SB categories";
      els.sbOptionList.appendChild(li);
      return;
    }

    function appendSbOption(cat) {
      const li = document.createElement("li");
      li.className = "combo-option" + (cat.category_id === state.selectedSbId ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(cat.category_id === state.selectedSbId));

      const nameSpan = document.createElement("span");
      nameSpan.textContent = cat.category;

      const badge = document.createElement("span");
      const anySaved = cat.wayfair_categories.some(function (w) { return w.has_saved; });
      badge.className = "combo-option-badge" + (anySaved ? " has-saved" : "");
      badge.textContent = cat.attribute_count + " attrs · " + cat.wayfair_categories.length + " WF";

      li.appendChild(nameSpan);
      li.appendChild(badge);
      li.addEventListener("click", function () {
        closeDropdowns(false);
        if (cat.category_id === state.selectedSbId) return;
        switchCategoryWithGuard(cat.category_id, null);
      });

      els.sbOptionList.appendChild(li);
    }

    if (showAllEntry) {
      appendSbOption(state.allCategories);
    }
    for (const cat of filtered) {
      appendSbOption(cat);
    }
  }

  function getFilteredWfCategoryItems() {
    const query = els.wfSearchInput.value.trim().toLowerCase();
    const sbObj = findSbCategoryObj(state.selectedSbId);
    const wfItems = sbObj ? sbObj.wayfair_categories : [];
    return wfItems.filter(function (wf) {
      return !query || wf.name.toLowerCase().includes(query);
    });
  }

  function renderWfDropdown() {
    els.wfOptionList.replaceChildren();

    const sbObj = findSbCategoryObj(state.selectedSbId);
    const wfItems = sbObj ? sbObj.wayfair_categories : [];
    const filtered = getFilteredWfCategoryItems();

    if (filtered.length === 0) {
      const li = document.createElement("li");
      li.className = "combo-empty";
      li.textContent = wfItems.length === 0 ? "No mapped Wayfair categories" : "No matching Wayfair categories";
      els.wfOptionList.appendChild(li);
      return;
    }

    for (const wf of filtered) {
      const wfId = wf.category_id;
      const isChecked = state.draftWfIds.includes(wfId);
      const li = document.createElement("li");
      li.className = "combo-option" + (isChecked ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isChecked));

      const leftWrap = document.createElement("label");
      leftWrap.className = "combo-option-left";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = isChecked;
      checkbox.addEventListener("change", function () {
        if (checkbox.checked) {
          if (!state.draftWfIds.includes(wfId)) {
            state.draftWfIds.push(wfId);
          }
        } else {
          state.draftWfIds = state.draftWfIds.filter(function (id) { return id !== wfId; });
        }
        renderWfDropdown();
      });

      const nameSpan = document.createElement("span");
      nameSpan.textContent = wf.name;
      nameSpan.title = wf.name + " (ID: " + wfId + ")";

      leftWrap.appendChild(checkbox);
      leftWrap.appendChild(nameSpan);

      const badge = document.createElement("span");
      badge.className = "combo-option-badge" + (wf.has_saved ? " has-saved" : "");
      badge.textContent = wf.has_saved
        ? wf.attribute_count + " attrs · Saved"
        : wf.attribute_count + " attrs";

      li.appendChild(leftWrap);
      li.appendChild(badge);
      els.wfOptionList.appendChild(li);
    }
  }

  function applyDraftWfSelection() {
    if (!state.selectedSbId) return;
    if (state.draftWfIds.length === 0) {
      showToast("Select at least one Wayfair category.", "error");
      state.draftWfIds = state.selectedWfIds.slice();
      renderWfDropdown();
      return;
    }

    const orderedDraft = state.mappedWfItems
      .map(function (w) { return w.id; })
      .filter(function (id) { return state.draftWfIds.includes(id); });
    if (arraysEqual(orderedDraft, state.selectedWfIds)) {
      return;
    }
    switchCategoryWithGuard(state.selectedSbId, orderedDraft);
  }

  function updatePtTriggerLabel() {
    const count = state.selectedPatternTypes.length;
    const total = state.patternTypes.length;
    if (count === 0) {
      els.ptTriggerText.textContent = "Select pattern type...";
    } else if (total > 0 && count === total) {
      els.ptTriggerText.textContent = "All Pattern Types (" + total + ")";
    } else if (count === 1) {
      els.ptTriggerText.textContent = state.selectedPatternTypes[0];
    } else {
      els.ptTriggerText.textContent = count + " Pattern Types";
    }
    els.ptTrigger.title = state.selectedPatternTypes.join(", ");
  }

  function renderPtDropdown() {
    els.ptOptionList.replaceChildren();
    for (const pt of state.patternTypes) {
      const isChecked = state.draftPatternTypes.includes(pt);
      const li = document.createElement("li");
      li.className = "combo-option" + (isChecked ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isChecked));

      const leftWrap = document.createElement("label");
      leftWrap.className = "combo-option-left";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = isChecked;
      checkbox.addEventListener("change", function () {
        if (checkbox.checked) {
          if (!state.draftPatternTypes.includes(pt)) {
            state.draftPatternTypes.push(pt);
          }
        } else {
          state.draftPatternTypes = state.draftPatternTypes.filter(function (x) { return x !== pt; });
        }
        renderPtDropdown();
      });

      const nameSpan = document.createElement("span");
      nameSpan.textContent = pt;

      leftWrap.appendChild(checkbox);
      leftWrap.appendChild(nameSpan);
      li.appendChild(leftWrap);
      els.ptOptionList.appendChild(li);
    }
  }

  function applyDraftPtSelection() {
    if (state.draftPatternTypes.length === 0) {
      showToast("Select at least one Pattern Type.", "error");
      state.draftPatternTypes = state.selectedPatternTypes.slice();
      renderPtDropdown();
      return;
    }

    const orderedDraft = state.patternTypes.filter(function (pt) {
      return state.draftPatternTypes.includes(pt);
    });
    if (arraysEqual(orderedDraft, state.selectedPatternTypes)) {
      return;
    }

    state.selectedPatternTypes = orderedDraft;
    updatePtTriggerLabel();
    syncUrlParams();
    saveUserSettings();
    refreshCategorySummary().then(function () {
      if (state.selectedSbId) {
        loadMappingData(state.selectedSbId, state.selectedWfIds);
      }
    });
  }

  const LINK_ATTR_FILTER_CFG = {
    stateKey: "selectedCategoryLinkAttr",
    trigger: els.linkAttrTrigger,
    triggerText: els.linkAttrTriggerText,
    optionList: els.linkAttrOptionList,
    labelPrefix: "1SB Category Link Attribute",
    allTitle: "Considering all 1SB category attributes",
  };

  const LAYER_NAV_FILTER_CFG = {
    stateKey: "selectedLayerNavigation",
    trigger: els.layerNavTrigger,
    triggerText: els.layerNavTriggerText,
    optionList: els.layerNavOptionList,
    labelPrefix: "Layer Navigation Attributes",
    allTitle: "Considering all Layer Navigation values",
  };

  function updateYesNoTriggerLabel(cfg) {
    const val = state[cfg.stateKey];
    if (!val) {
      cfg.triggerText.textContent = "All";
      cfg.trigger.classList.remove("filter-active");
      cfg.trigger.title = cfg.allTitle;
    } else {
      cfg.triggerText.textContent = val;
      cfg.trigger.classList.add("filter-active");
      cfg.trigger.title = cfg.labelPrefix + ": " + val;
    }
  }

  function applyYesNoSelection(cfg, nextValue) {
    const current = state[cfg.stateKey];
    const resolved = nextValue === current && nextValue !== "" ? "" : nextValue;
    closeDropdowns(false);
    if (resolved === current) {
      return;
    }
    state[cfg.stateKey] = resolved;
    updateYesNoTriggerLabel(cfg);
    renderYesNoDropdown(cfg);
    syncUrlParams();
    saveUserSettings();
    refreshCategorySummary().then(function () {
      if (state.selectedSbId) {
        loadMappingData(state.selectedSbId, state.selectedWfIds);
      }
    });
  }

  function renderYesNoDropdown(cfg) {
    cfg.optionList.replaceChildren();
    for (const opt of YES_NO_FILTER_OPTIONS) {
      const isSelected = state[cfg.stateKey] === opt.value;
      const li = document.createElement("li");
      li.className = "combo-option" + (isSelected ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isSelected));

      const nameSpan = document.createElement("span");
      nameSpan.textContent = opt.label;
      li.appendChild(nameSpan);

      li.addEventListener("click", function () {
        applyYesNoSelection(cfg, opt.value);
      });
      cfg.optionList.appendChild(li);
    }
  }

  function isGlobalActionEnabled(actionKey) {
    return state.selectedGlobalActions.has(actionKey);
  }

  function isEffectiveGlobalAction(actionKey) {
    return state.selectedSbId === ALL_CATEGORIES_ID || state.selectedGlobalActions.has(actionKey);
  }

  function updateGlobalActionTriggerLabel() {
    if (!els.globalActionTriggerText || !els.globalActionTrigger) return;
    const selected = GLOBAL_ACTION_OPTIONS.filter(function (opt) {
      return state.selectedGlobalActions.has(opt.value);
    });
    const allCatsSuffix = state.selectedSbId === ALL_CATEGORIES_ID
      ? " (All Categories active: all actions run globally)"
      : "";
    if (selected.length === 0) {
      els.globalActionTriggerText.textContent = "None";
      els.globalActionTrigger.classList.remove("filter-active");
      els.globalActionTrigger.title = "Global Action: None (actions apply to current selection only)" + allCatsSuffix;
    } else if (selected.length === GLOBAL_ACTION_OPTIONS.length) {
      els.globalActionTriggerText.textContent = "All (3)";
      els.globalActionTrigger.classList.add("filter-active");
      els.globalActionTrigger.title = "Global Action: Map, Unmap/Clear, Reject" + allCatsSuffix;
    } else {
      const labels = selected.map(function (opt) { return opt.label; });
      els.globalActionTriggerText.textContent = labels.join(", ");
      els.globalActionTrigger.classList.add("filter-active");
      els.globalActionTrigger.title = "Global Action: " + labels.join(", ") + allCatsSuffix;
    }
  }

  function applyGlobalActionsChanged() {
    updateGlobalActionTriggerLabel();
    renderGlobalActionDropdown();
    syncUrlParams();
    saveUserSettings();
    renderRows();
  }

  function renderGlobalActionDropdown() {
    if (!els.globalActionOptionList) return;
    els.globalActionOptionList.replaceChildren();
    for (const opt of GLOBAL_ACTION_OPTIONS) {
      const isChecked = state.selectedGlobalActions.has(opt.value);
      const li = document.createElement("li");
      li.className = "combo-option" + (isChecked ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isChecked));

      const leftWrap = document.createElement("label");
      leftWrap.className = "combo-option-left";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = isChecked;
      checkbox.addEventListener("change", function () {
        if (checkbox.checked) {
          state.selectedGlobalActions.add(opt.value);
        } else {
          state.selectedGlobalActions.delete(opt.value);
        }
        applyGlobalActionsChanged();
      });

      const nameSpan = document.createElement("span");
      nameSpan.textContent = opt.label;

      leftWrap.appendChild(checkbox);
      leftWrap.appendChild(nameSpan);
      li.appendChild(leftWrap);
      els.globalActionOptionList.appendChild(li);
    }
  }

  function updateStatusTriggerLabel() {
    const selected = STATUS_FILTER_OPTIONS.filter(function (opt) {
      return state.selectedStatusFilters.has(opt.value);
    });
    if (selected.length === 0 || selected.length === STATUS_FILTER_OPTIONS.length) {
      els.statusTriggerText.textContent = selected.length === STATUS_FILTER_OPTIONS.length ? "All (3)" : "All";
      els.statusTrigger.classList.toggle("filter-active", false);
      els.statusTrigger.title = "Showing all statuses";
    } else {
      const labels = selected.map(function (opt) { return opt.label; });
      els.statusTriggerText.textContent = labels.join(", ");
      els.statusTrigger.classList.add("filter-active");
      els.statusTrigger.title = "Filtered by: " + labels.join(", ");
    }
  }

  function renderStatusDropdown() {
    els.statusOptionList.replaceChildren();
    for (const opt of STATUS_FILTER_OPTIONS) {
      const isChecked = state.selectedStatusFilters.has(opt.value);
      const li = document.createElement("li");
      li.className = "combo-option" + (isChecked ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isChecked));

      const leftWrap = document.createElement("label");
      leftWrap.className = "combo-option-left";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = isChecked;
      checkbox.addEventListener("change", function () {
        if (checkbox.checked) {
          state.selectedStatusFilters.add(opt.value);
        } else {
          state.selectedStatusFilters.delete(opt.value);
        }
        updateStatusTriggerLabel();
        renderStatusDropdown();
        syncUrlParams();
        saveUserSettings();
        if (els.gridBody) els.gridBody.scrollTop = 0;
        if (els.sbGridPane) els.sbGridPane.scrollTop = 0;
        if (els.wfGridPane) els.wfGridPane.scrollTop = 0;
        renderRows();
      });

      const nameSpan = document.createElement("span");
      nameSpan.textContent = opt.label;

      leftWrap.appendChild(checkbox);
      leftWrap.appendChild(nameSpan);
      li.appendChild(leftWrap);
      els.statusOptionList.appendChild(li);
    }
  }

  function closeDropdowns(applyPending) {
    const wfWasOpen = !els.wfDropdown.classList.contains("hidden");
    const ptWasOpen = !els.ptDropdown.classList.contains("hidden");
    els.sbDropdown.classList.add("hidden");
    els.wfDropdown.classList.add("hidden");
    els.ptDropdown.classList.add("hidden");
    els.linkAttrDropdown.classList.add("hidden");
    els.layerNavDropdown.classList.add("hidden");
    els.statusDropdown.classList.add("hidden");
    if (els.globalActionDropdown) els.globalActionDropdown.classList.add("hidden");
    if (els.compareWfDropdown) els.compareWfDropdown.classList.add("hidden");
    if (els.compareMatchDropdown) els.compareMatchDropdown.classList.add("hidden");
    els.sbTrigger.setAttribute("aria-expanded", "false");
    els.wfTrigger.setAttribute("aria-expanded", "false");
    els.ptTrigger.setAttribute("aria-expanded", "false");
    els.linkAttrTrigger.setAttribute("aria-expanded", "false");
    els.layerNavTrigger.setAttribute("aria-expanded", "false");
    els.statusTrigger.setAttribute("aria-expanded", "false");
    if (els.globalActionTrigger) els.globalActionTrigger.setAttribute("aria-expanded", "false");
    if (els.compareWfTrigger) els.compareWfTrigger.setAttribute("aria-expanded", "false");
    if (els.compareMatchTrigger) els.compareMatchTrigger.setAttribute("aria-expanded", "false");
    if (applyPending && wfWasOpen) {
      applyDraftWfSelection();
    }
    if (applyPending && ptWasOpen) {
      applyDraftPtSelection();
    }
  }

  function stopDragAutoScroll() {
    state.dragClientY = null;
    if (state.scrollRafId !== null) {
      window.cancelAnimationFrame(state.scrollRafId);
      state.scrollRafId = null;
    }
    if (els.gridBody) els.gridBody.classList.remove("scroll-edge-top", "scroll-edge-bottom");
    if (els.sbGridPane) els.sbGridPane.classList.remove("scroll-edge-top", "scroll-edge-bottom");
    if (els.wfGridPane) els.wfGridPane.classList.remove("scroll-edge-top", "scroll-edge-bottom");
  }

  function stepDragAutoScroll() {
    if (!state.drag || state.dragClientY === null) {
      stopDragAutoScroll();
      return;
    }

    const isPairedScroll = Boolean(els.gridBody && els.gridBody.classList.contains("paired-scroll-mode"));
    const panes = isPairedScroll
      ? [els.gridBody]
      : (state.drag.kind === "pair"
          ? [els.sbGridPane, els.wfGridPane].filter(Boolean)
          : [state.drag.side === "1sb" ? els.sbGridPane : els.wfGridPane].filter(Boolean));
    if (panes.length === 0) {
      stopDragAutoScroll();
      return;
    }

    const bodyRect = els.gridBody.getBoundingClientRect();
    const y = state.dragClientY;
    const edgeZone = 110;
    const topThreshold = bodyRect.top + edgeZone;
    const bottomThreshold = bodyRect.bottom - edgeZone;

    if (y < topThreshold) {
      const dist = topThreshold - y;
      const ratio = Math.min(1, Math.max(0.2, dist / (edgeZone + 60)));
      const delta = Math.round(5 + ratio * 18);
      let anyScrolled = false;
      for (const pane of panes) {
        let paneScrolled = false;
        if (pane.scrollTop > 0) {
          pane.scrollTop -= delta;
          paneScrolled = true;
          anyScrolled = true;
        }
        pane.classList.toggle("scroll-edge-top", paneScrolled);
        pane.classList.remove("scroll-edge-bottom");
      }
      if (!anyScrolled && window.scrollY > 0) {
        window.scrollBy(0, -delta);
      }
    } else if (y > bottomThreshold) {
      const dist = y - bottomThreshold;
      const ratio = Math.min(1, Math.max(0.2, dist / (edgeZone + 60)));
      const delta = Math.round(5 + ratio * 18);
      let anyScrolled = false;
      for (const pane of panes) {
        let paneScrolled = false;
        const maxScroll = pane.scrollHeight - pane.clientHeight;
        if (pane.scrollTop < maxScroll) {
          pane.scrollTop += delta;
          paneScrolled = true;
          anyScrolled = true;
        }
        pane.classList.toggle("scroll-edge-bottom", paneScrolled);
        pane.classList.remove("scroll-edge-top");
      }
      if (!anyScrolled) {
        const winMax = document.documentElement.scrollHeight - window.innerHeight;
        if (window.scrollY < winMax) {
          window.scrollBy(0, delta);
        }
      }
    } else {
      for (const pane of panes) {
        pane.classList.remove("scroll-edge-top", "scroll-edge-bottom");
      }
    }

    state.scrollRafId = window.requestAnimationFrame(stepDragAutoScroll);
  }

  function startDragAutoScroll() {
    if (state.scrollRafId === null) {
      state.scrollRafId = window.requestAnimationFrame(stepDragAutoScroll);
    }
  }

  function clearDropIndicators() {
    const cls = ["cell-drop-target", "cell-drop-forbidden", "row-drop-target"];
    for (const name of cls) {
      const nodes = els.gridBody.querySelectorAll("." + name);
      nodes.forEach(function (el) { el.classList.remove(name); });
    }
  }

  function getMappedSbId(row) {
    if (!row || !row.is_mapped) return null;
    if (row.mapped_1sb_id !== null && row.mapped_1sb_id !== undefined && row.mapped_1sb_id !== "") {
      return String(row.mapped_1sb_id);
    }
    return row["1sb"] ? String(row["1sb"].id) : null;
  }

  function getMappedSbName(row) {
    if (!row || !row.is_mapped) return "";
    if (typeof row.mapped_1sb === "string" && row.mapped_1sb) return row.mapped_1sb;
    if (row["1sb"]) return row["1sb"].attribute;
    const sbId = getMappedSbId(row);
    return sbId && state.sbMeta[sbId] ? state.sbMeta[sbId].name : "";
  }

  function getMappedGroupIndices(sbId) {
    const indices = [];
    for (let i = 0; i < state.rows.length; i += 1) {
      if (state.rows[i].is_mapped && getMappedSbId(state.rows[i]) === sbId) {
        indices.push(i);
      }
    }
    return indices;
  }

  function getMappedGroupCounts() {
    const counts = new Map();
    for (const row of state.rows) {
      if (row.is_mapped) {
        const sbId = getMappedSbId(row);
        if (sbId) counts.set(sbId, (counts.get(sbId) || 0) + 1);
      } else if (row.wayfair && row.wayfair.status === "mapped" && row.wayfair.mapped_to_id) {
        const sbId = String(row.wayfair.mapped_to_id);
        counts.set(sbId, (counts.get(sbId) || 0) + 1);
      }
    }
    return counts;
  }

  function getLastMappedRowIdx() {
    for (let i = state.rows.length - 1; i >= 0; i -= 1) {
      if (state.rows[i].is_mapped) return i;
    }
    return -1;
  }

  function isWfRowMappedToSb(row, sbId) {
    if (!row || !row.wayfair || !sbId) return false;
    const target = String(sbId);
    return Boolean(
      (row.is_mapped && getMappedSbId(row) === target) ||
      (!row.is_mapped && row.wayfair.status === "mapped" && String(row.wayfair.mapped_to_id || "") === target)
    );
  }

  function getCompareCandidatesForSb(sbId) {
    if (!sbId) return [];
    const seen = new Set();
    const unmappedList = [];
    const mappedList = [];

    for (const row of state.rows) {
      if (!row.wayfair) continue;
      const wfId = String(row.wayfair.id);
      if (seen.has(wfId)) continue;

      const isMappedToSb =
        (row.is_mapped && getMappedSbId(row) === sbId) ||
        (!row.is_mapped && row.wayfair.status === "mapped" && String(row.wayfair.mapped_to_id || "") === sbId);

      if (isMappedToSb) {
        seen.add(wfId);
        mappedList.push({ id: wfId, is_mapped: true });
      } else if (!row.is_mapped && row.wayfair.status === "normal" && state.selectedLinkWfIds.has(wfId)) {
        seen.add(wfId);
        unmappedList.push({ id: wfId, is_mapped: false });
      }
    }

    return unmappedList.concat(mappedList);
  }

  function isSbMappedInAnyCategory(sbId) {
    if (!sbId) return false;
    return state.categories.some(function (c) {
      return Array.isArray(c.attributes) && c.attributes.some(function (a) {
        return String(a.id) === String(sbId) && (a.mapped_count || 0) > 0;
      });
    });
  }

  function updateLinkButton() {
    const sbSelected = Boolean(state.selectedLinkSbId);
    const wfCount = state.selectedLinkWfIds.size;
    els.linkSelectedBtn.disabled = !(sbSelected && wfCount > 0);
    els.linkSelectedBtn.textContent = sbSelected && wfCount > 0
      ? "Map (1 ↔ " + wfCount + ")"
      : "Map";
    els.linkSelectedBtn.title = sbSelected && wfCount > 0
      ? (isEffectiveGlobalAction("map")
          ? "Map selected 1SB attribute to " + wfCount + " Wayfair attribute(s) across all matching categories"
          : "Map selected 1SB attribute to " + wfCount + " Wayfair attribute(s)")
      : "Select 1 1SB attribute and 1+ unmapped Wayfair attributes to map";

    if (els.unmapSelectedBtn) {
      const mappedCounts = sbSelected ? getMappedGroupCounts() : null;
      const mappedInView = mappedCounts ? (mappedCounts.get(state.selectedLinkSbId) || 0) : 0;
      const mappedGlobally =
        sbSelected &&
        isEffectiveGlobalAction("unmap") &&
        mappedInView === 0 &&
        isSbMappedInAnyCategory(state.selectedLinkSbId);
      const canUnmap = mappedInView > 0 || mappedGlobally;
      els.unmapSelectedBtn.disabled = !canUnmap;
      els.unmapSelectedBtn.textContent = mappedInView > 0
        ? "Unmap (" + mappedInView + ")"
        : mappedGlobally
          ? "Unmap (Global)"
          : "Unmap";
      els.unmapSelectedBtn.title = !sbSelected
        ? "Select 1 mapped 1SB attribute to unmap its Wayfair attributes"
        : !canUnmap
          ? "Selected 1SB attribute has no mapped Wayfair attributes to unmap"
          : isEffectiveGlobalAction("unmap")
            ? "Unmap all Wayfair attributes linked to selected 1SB attribute across all categories"
            : "Unmap all Wayfair attributes linked to selected 1SB attribute in the current selection";
    }

    if (els.compareSelectedBtn) {
      const candidates = sbSelected ? getCompareCandidatesForSb(state.selectedLinkSbId) : [];
      const canCompare = sbSelected && candidates.length > 0;
      els.compareSelectedBtn.disabled = !canCompare;
      els.compareSelectedBtn.textContent = canCompare
        ? "Compare (1 ↔ " + candidates.length + ")"
        : "Compare";
      const mappedExtra = candidates.filter(function (c) { return c.is_mapped; }).length;
      els.compareSelectedBtn.title = canCompare
        ? "Compare 1SB options against " + candidates.length + " Wayfair attribute(s)" +
          (mappedExtra > 0 ? " (including " + mappedExtra + " already mapped)" : "")
        : "Select 1 1SB attribute and at least 1 Wayfair attribute (or a mapped 1SB attribute) to compare options";
    }
  }

  function updateCompareWfTriggerLabel() {
    const cmp = state.compare;
    const total = cmp.candidates.length;
    const selCount = cmp.selectedWfIds.size;
    if (selCount === total) {
      els.compareWfTriggerText.textContent = "All (" + total + ")";
      els.compareWfTrigger.classList.remove("filter-active");
    } else if (selCount === 0) {
      els.compareWfTriggerText.textContent = "None (0)";
      els.compareWfTrigger.classList.add("filter-active");
    } else {
      els.compareWfTriggerText.textContent = selCount + " / " + total + " selected";
      els.compareWfTrigger.classList.add("filter-active");
    }
  }

  function renderCompareWfDropdown() {
    els.compareWfOptionList.replaceChildren();
    const cmp = state.compare;
    for (const cand of cmp.candidates) {
      const isChecked = cmp.selectedWfIds.has(cand.id);
      const li = document.createElement("li");
      li.className = "combo-option" + (isChecked ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isChecked));

      const leftWrap = document.createElement("label");
      leftWrap.className = "combo-option-left";

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = isChecked;
      cb.addEventListener("change", function () {
        if (cb.checked) {
          cmp.selectedWfIds.add(cand.id);
        } else {
          cmp.selectedWfIds.delete(cand.id);
        }
        updateCompareWfTriggerLabel();
        renderCompareWfDropdown();
        fetchCompareData();
      });

      const nameSpan = document.createElement("span");
      nameSpan.textContent = cand.name + " (" + (cand.options_count || 0) + " opts)";
      leftWrap.appendChild(cb);
      leftWrap.appendChild(nameSpan);
      li.appendChild(leftWrap);

      if (cand.is_mapped) {
        const tag = document.createElement("span");
        tag.className = "compare-mapped-tag";
        tag.textContent = "Mapped";
        li.appendChild(tag);
      }
      els.compareWfOptionList.appendChild(li);
    }
  }

  function updateCompareMatchTriggerLabel() {
    const val = state.compare.matchExists;
    if (!val) {
      els.compareMatchTriggerText.textContent = "All";
      els.compareMatchTrigger.classList.remove("filter-active");
    } else {
      els.compareMatchTriggerText.textContent = val;
      els.compareMatchTrigger.classList.add("filter-active");
    }
  }

  function renderCompareMatchDropdown() {
    els.compareMatchOptionList.replaceChildren();
    for (const opt of YES_NO_FILTER_OPTIONS) {
      const isSelected = state.compare.matchExists === opt.value;
      const li = document.createElement("li");
      li.className = "combo-option" + (isSelected ? " selected" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(isSelected));

      const span = document.createElement("span");
      span.textContent = opt.label;
      li.appendChild(span);

      li.addEventListener("click", function () {
        const nextVal = opt.value === state.compare.matchExists && opt.value !== "" ? "" : opt.value;
        closeDropdowns(false);
        if (nextVal === state.compare.matchExists) return;
        state.compare.matchExists = nextVal;
        updateCompareMatchTriggerLabel();
        renderCompareMatchDropdown();
        fetchCompareData();
      });
      els.compareMatchOptionList.appendChild(li);
    }
  }

  function buildCompareRequestBody(overrideSeed) {
    const cmp = state.compare;
    return {
      sb_category_id: cmp.sbCategoryId,
      wf_category_ids: cmp.wfCategoryIds,
      sb_attribute_id: cmp.sbAttrId,
      candidate_wf_attrs: cmp.candidates.map(function (c) {
        return { id: c.id, is_mapped: Boolean(c.is_mapped) };
      }),
      selected_wf_attr_ids: Array.from(cmp.selectedWfIds),
      search: cmp.searchQuery,
      match_exists: cmp.matchExists,
      sample_seed: typeof overrideSeed === "number" ? overrideSeed : cmp.sampleSeed,
    };
  }

  function renderCompareTable(loading) {
    const cmp = state.compare;
    els.compareClearSearchBtn.classList.toggle("hidden", cmp.searchQuery.trim().length === 0);

    els.compareTableHead.replaceChildren();
    els.compareTableBody.replaceChildren();

    if (loading) {
      els.compareCountMeta.textContent = "Loading...";
      els.compareTable.classList.add("hidden");
      els.compareEmptyState.textContent = "Comparing options...";
      els.compareEmptyState.classList.remove("hidden");
      els.compareExportBtn.disabled = true;
      return;
    }

    els.compareExportBtn.disabled = cmp.totalSbOptions === 0;

    const trHead = document.createElement("tr");
    const thSb = document.createElement("th");
    thSb.className = "compare-th-sb";
    const sbHeadSpan = document.createElement("span");
    sbHeadSpan.className = "compare-th-title";
    sbHeadSpan.textContent = "1SB: " + cmp.sbAttrName;
    sbHeadSpan.title = "1SB: " + cmp.sbAttrName + " (" + cmp.totalSbOptions + " total options)";
    thSb.appendChild(sbHeadSpan);
    trHead.appendChild(thSb);

    for (const col of cmp.activeColumns) {
      const th = document.createElement("th");
      if (col.is_mapped) th.className = "compare-th-mapped";
      const titleSpan = document.createElement("span");
      titleSpan.className = "compare-th-title";
      titleSpan.textContent = col.name;
      titleSpan.title = col.name + (col.is_mapped ? " (Mapped)" : "");
      th.appendChild(titleSpan);
      if (col.is_mapped) {
        const tag = document.createElement("span");
        tag.className = "compare-mapped-tag";
        tag.textContent = "Mapped";
        th.appendChild(tag);
      }
      trHead.appendChild(th);
    }
    els.compareTableHead.appendChild(trHead);

    if (cmp.totalSbOptions === 0) {
      els.compareCountMeta.textContent = "0 1SB options";
      els.compareTable.classList.add("hidden");
      els.compareEmptyState.textContent = "No options found for this 1SB attribute in attribute-option.xlsx.";
      els.compareEmptyState.classList.remove("hidden");
      return;
    }

    if (cmp.isSampled) {
      els.compareCountMeta.textContent =
        "Showing " + cmp.rows.length + " random of " + cmp.totalSbOptions + " options";
    } else if (cmp.totalMatchingOptions > cmp.rows.length) {
      els.compareCountMeta.textContent =
        "Showing " + cmp.rows.length + " of " + cmp.totalMatchingOptions + " matching options";
    } else {
      els.compareCountMeta.textContent =
        cmp.rows.length + " of " + cmp.totalSbOptions + " options";
    }

    if (cmp.rows.length === 0) {
      els.compareTable.classList.remove("hidden");
      els.compareEmptyState.textContent = "No matching 1SB options found for the current filters.";
      els.compareEmptyState.classList.remove("hidden");
      return;
    }

    els.compareTable.classList.remove("hidden");
    els.compareEmptyState.classList.add("hidden");

    const frag = document.createDocumentFragment();
    for (const item of cmp.rows) {
      const tr = document.createElement("tr");
      const tdSb = document.createElement("td");
      tdSb.className = "compare-td-sb";
      tdSb.textContent = item.sb_option;
      tr.appendChild(tdSb);

      for (const col of cmp.activeColumns) {
        const td = document.createElement("td");
        const val = (item.matches && item.matches[col.id]) || "";
        if (val) {
          td.className = "compare-td-match";
          td.textContent = val;
        } else {
          td.className = "compare-td-blank";
        }
        tr.appendChild(td);
      }
      frag.appendChild(tr);
    }
    els.compareTableBody.appendChild(frag);
  }

  async function fetchCompareData() {
    const cmp = state.compare;
    if (!cmp.open || !cmp.sbCategoryId || !cmp.sbAttrId) return;
    cmp.requestSeq += 1;
    const reqId = cmp.requestSeq;

    try {
      const res = await fetch("/api/compare-options", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildCompareRequestBody()),
      });
      const data = await res.json();
      if (reqId !== state.compare.requestSeq) return;
      if (!res.ok) {
        showToast(data.error || "Failed to compare attribute options.", "error");
        return;
      }

      cmp.candidates = Array.isArray(data.candidates) ? data.candidates : [];
      cmp.activeColumns = Array.isArray(data.active_columns) ? data.active_columns : [];
      cmp.selectedWfIds = new Set(Array.isArray(data.selected_wf_attr_ids) ? data.selected_wf_attr_ids : []);
      cmp.rows = Array.isArray(data.rows) ? data.rows : [];
      cmp.totalSbOptions = data.total_sb_options || 0;
      cmp.totalMatchingOptions = data.total_matching_options || 0;
      cmp.isSampled = Boolean(data.is_sampled);
      cmp.displayLimit = data.display_limit || RIGHT_OPTIONS_PAGE_SIZE;

      updateCompareWfTriggerLabel();
      renderCompareWfDropdown();
      updateCompareMatchTriggerLabel();
      renderCompareMatchDropdown();
      renderCompareTable(false);
    } catch (_err) {
      if (reqId === state.compare.requestSeq) {
        showToast("Network error comparing attribute options.", "error");
      }
    }
  }

  function openCompareModal() {
    const sbId = state.selectedLinkSbId;
    if (!sbId) return;
    const initialCandidates = getCompareCandidatesForSb(sbId);
    if (initialCandidates.length === 0) return;

    const sbMeta = state.sbMeta[sbId] || {};
    const cmp = state.compare;
    if (cmp.searchTimerId !== null) {
      window.clearTimeout(cmp.searchTimerId);
      cmp.searchTimerId = null;
    }

    cmp.open = true;
    cmp.sbCategoryId = state.selectedSbId;
    cmp.wfCategoryIds = state.selectedWfIds.slice();
    cmp.sbAttrId = sbId;
    cmp.sbAttrName = sbMeta.name || sbId;
    cmp.candidates = initialCandidates.map(function (c) {
      const m = state.wfMeta[c.id] || {};
      return {
        id: c.id,
        name: m.name || c.id,
        is_mapped: c.is_mapped,
        options_count: m.options_count || 0,
      };
    });
    cmp.selectedWfIds = new Set(cmp.candidates.map(function (c) { return c.id; }));
    cmp.searchQuery = "";
    cmp.matchExists = "";
    cmp.sampleSeed = Math.floor(Math.random() * 1000000) + 1;
    cmp.rows = [];
    cmp.activeColumns = cmp.candidates.slice();

    els.compareSearchInput.value = "";
    els.compareModalTitle.textContent = "Compare Options: " + cmp.sbAttrName;
    els.compareModalSubtitle.textContent =
      (state.selectedSbName || state.selectedSbId) + " · " + cmp.candidates.length + " Wayfair attribute(s)";
    updateCompareWfTriggerLabel();
    renderCompareWfDropdown();
    updateCompareMatchTriggerLabel();
    renderCompareMatchDropdown();
    renderCompareTable(true);

    els.compareModal.classList.remove("hidden");
    els.compareSearchInput.focus();
    fetchCompareData();
  }

  function closeCompareModal() {
    const cmp = state.compare;
    if (cmp.searchTimerId !== null) {
      window.clearTimeout(cmp.searchTimerId);
      cmp.searchTimerId = null;
    }
    cmp.open = false;
    closeDropdowns(false);
    els.compareModal.classList.add("hidden");
  }

  async function exportCompareExcel() {
    const cmp = state.compare;
    if (!cmp.open || cmp.exporting || cmp.totalSbOptions === 0) return;
    cmp.exporting = true;
    els.compareExportBtn.disabled = true;
    els.compareExportBtn.textContent = "Exporting...";

    try {
      const res = await fetch("/api/compare-options/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildCompareRequestBody()),
      });
      if (!res.ok) {
        let msg = "Failed to export comparison Excel.";
        try {
          const errData = await res.json();
          if (errData && errData.error) msg = errData.error;
        } catch (_e) {}
        showToast(msg, "error");
        return;
      }

      const blob = await res.blob();
      const disp = res.headers.get("Content-Disposition") || "";
      const m = /filename="([^"]+)"/i.exec(disp);
      const filename = m && m[1] ? m[1] : "compare_options.xlsx";
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (_err) {
      showToast("Network error exporting comparison Excel.", "error");
    } finally {
      cmp.exporting = false;
      els.compareExportBtn.disabled = state.compare.totalSbOptions === 0;
      els.compareExportBtn.textContent = "Export Excel";
    }
  }

  function handleRejectAttribute(rowIdx, side) {
    const row = state.rows[rowIdx];
    if (!row || row.is_mapped) return;
    const cell = row[side];
    if (!cell || cell.status === "rejected" || cell.status === "mapped") return;

    if (side === "1sb" && state.selectedLinkSbId === cell.id) {
      state.selectedLinkSbId = "";
    }
    if (side === "wayfair") {
      state.selectedLinkWfIds.delete(cell.id);
    }

    cell.status = "rejected";
    row[side] = null;

    const tailRow = {
      position: state.rows.length,
      "1sb": null,
      wayfair: null,
      is_mapped: false,
      mapped_1sb_id: null,
      mapped_1sb: null,
    };
    tailRow[side] = cell;
    state.rows.push(tailRow);

    compactUnmappedColumns();
    if (isEffectiveGlobalAction("reject")) {
      state.pendingGlobalOps.push({
        kind: "reject",
        side: side,
        attribute_id: String(cell.id),
        action: "reject",
      });
    }
    saveChangesImmediately();
    renderRows();
  }

  function handleLinkSelected() {
    const sbId = state.selectedLinkSbId;
    const wfIdList = Array.from(state.selectedLinkWfIds);
    if (!sbId || wfIdList.length === 0) return;

    const sbInfo = state.sbMeta[sbId];
    const sbName = sbInfo ? sbInfo.name : "";
    if (!sbName) return;

    const wfSet = new Set(wfIdList);
    for (const r of state.rows) {
      if (r["1sb"] && r["1sb"].id === sbId && r["1sb"].status === "rejected") return;
      if (r.wayfair && wfSet.has(r.wayfair.id) && (r.is_mapped || r.wayfair.status !== "normal")) return;
    }

    if (isEffectiveGlobalAction("map")) {
      state.pendingGlobalOps.push({
        kind: "map",
        sb_attribute_id: String(sbId),
        wf_attribute_ids: wfIdList.map(String),
        display_format: state.displayFormat,
      });
    }

    if (state.displayFormat === "default") {
      for (const r of state.rows) {
        if (r["1sb"] && r["1sb"].id === sbId) {
          r["1sb"].status = "mapped";
        }
        if (r.wayfair && wfSet.has(r.wayfair.id)) {
          r.wayfair.status = "mapped";
          r.wayfair.mapped_to_id = sbId;
          r.wayfair.mapped_to = sbName;
        }
      }
      state.selectedLinkSbId = "";
      state.selectedLinkWfIds.clear();
      saveChangesImmediately();
      renderRows();
      return;
    }

    const existingGroup = getMappedGroupIndices(sbId);

    for (const r of state.rows) {
      if (r.wayfair && wfSet.has(r.wayfair.id)) {
        r.wayfair = null;
      }
    }

    if (existingGroup.length === 0) {
      for (const r of state.rows) {
        if (r["1sb"] && r["1sb"].id === sbId) {
          r["1sb"] = null;
        }
      }
      compactUnmappedColumns();

      const insertIdx = getLastMappedRowIdx() + 1;
      const newRows = wfIdList.map(function (wfId, idx) {
        const wfName = state.wfMeta[wfId] ? state.wfMeta[wfId].name : wfId;
        return {
          position: 0,
          "1sb": idx === 0 ? { id: sbId, attribute: sbName, status: "mapped" } : null,
          wayfair: { id: wfId, attribute: wfName, status: "mapped" },
          is_mapped: true,
          mapped_1sb_id: sbId,
          mapped_1sb: sbName,
        };
      });
      state.rows.splice(insertIdx, 0, ...newRows);
    } else {
      compactUnmappedColumns();
      const updatedGroup = getMappedGroupIndices(sbId);
      const insertIdx = updatedGroup[updatedGroup.length - 1] + 1;
      const contRows = wfIdList.map(function (wfId) {
        const wfName = state.wfMeta[wfId] ? state.wfMeta[wfId].name : wfId;
        return {
          position: 0,
          "1sb": null,
          wayfair: { id: wfId, attribute: wfName, status: "mapped" },
          is_mapped: true,
          mapped_1sb_id: sbId,
          mapped_1sb: sbName,
        };
      });
      state.rows.splice(insertIdx, 0, ...contRows);
    }

    state.selectedLinkSbId = "";
    state.selectedLinkWfIds.clear();
    compactUnmappedColumns();
    saveChangesImmediately();
    renderRows();
  }

  function handleClearRow(rowIdx) {
    const row = state.rows[rowIdx];
    if (!row) return;
    const changed =
      row.is_mapped ||
      (row["1sb"] && row["1sb"].status !== "normal") ||
      (row.wayfair && row.wayfair.status !== "normal");
    if (!changed) return;

    if (row.is_mapped) {
      const mSbId = getMappedSbId(row);
      const mSbName = getMappedSbName(row);
      const wfCell = row.wayfair;
      if (wfCell) {
        if (isEffectiveGlobalAction("unmap")) {
          state.pendingGlobalOps.push({
            kind: "unmap",
            side: "wayfair",
            attribute_id: String(wfCell.id),
          });
        }
        wfCell.status = "normal";
        delete wfCell.mapped_to_id;
        delete wfCell.mapped_to;
      }

      const groupIndices = getMappedGroupIndices(mSbId);
      if (groupIndices.length > 1) {
        if (row["1sb"] !== null) {
          const nextIdx = groupIndices.find(function (idx) { return idx !== rowIdx; });
          if (nextIdx !== undefined) {
            state.rows[nextIdx]["1sb"] = { id: mSbId, attribute: mSbName, status: "mapped" };
          }
        }
        state.rows.splice(rowIdx, 1);
        compactUnmappedColumns();

        if (wfCell) {
          const insertIdx = getLastMappedRowIdx() + 1;
          state.rows.splice(insertIdx, 0, {
            position: 0,
            "1sb": null,
            wayfair: wfCell,
            is_mapped: false,
            mapped_1sb_id: null,
            mapped_1sb: null,
          });
        }
      } else {
        row.is_mapped = false;
        row.mapped_1sb_id = null;
        row.mapped_1sb = null;
        if (row["1sb"]) row["1sb"].status = "normal";
        const lastMappedIdx = getLastMappedRowIdx();
        if (rowIdx < lastMappedIdx) {
          const moved = state.rows.splice(rowIdx, 1)[0];
          state.rows.splice(lastMappedIdx, 0, moved);
        }
      }
    } else {
      if (row["1sb"] && row["1sb"].status === "rejected") {
        if (isEffectiveGlobalAction("unmap")) {
          state.pendingGlobalOps.push({
            kind: "reject",
            side: "1sb",
            attribute_id: String(row["1sb"].id),
            action: "clear",
          });
        }
        row["1sb"].status = "normal";
      }
      if (row.wayfair && row.wayfair.status === "rejected") {
        if (isEffectiveGlobalAction("unmap")) {
          state.pendingGlobalOps.push({
            kind: "reject",
            side: "wayfair",
            attribute_id: String(row.wayfair.id),
            action: "clear",
          });
        }
        row.wayfair.status = "normal";
      }
    }

    compactUnmappedColumns();
    saveChangesImmediately();
    renderRows();
  }

  function handleUndoRejectAttribute(rowIdx, side) {
    const row = state.rows[rowIdx];
    if (!row || row.is_mapped) return;
    const cell = row[side];
    if (!cell || cell.status !== "rejected") return;
    cell.status = "normal";
    if (isEffectiveGlobalAction("unmap")) {
      state.pendingGlobalOps.push({
        kind: "reject",
        side: side,
        attribute_id: String(cell.id),
        action: "clear",
      });
    }
    compactUnmappedColumns();
    saveChangesImmediately();
    renderRows();
  }

  function handleUnmapSelected() {
    const sbId = state.selectedLinkSbId;
    if (!sbId) return;
    const mappedInView = getMappedGroupCounts().get(sbId) || 0;
    const mappedGlobally = isEffectiveGlobalAction("unmap") && mappedInView === 0 && isSbMappedInAnyCategory(sbId);
    if (mappedInView === 0 && !mappedGlobally) return;

    state.selectedLinkSbId = "";
    state.selectedLinkWfIds.clear();

    if (mappedInView > 0) {
      handleClearMappedSb(sbId);
      return;
    }

    state.pendingGlobalOps.push({
      kind: "unmap",
      side: "1sb",
      attribute_id: String(sbId),
    });
    saveChangesImmediately();
    renderRows();
  }

  function handleClearMappedWf(rowIdx) {
    const row = state.rows[rowIdx];
    if (!row || row.is_mapped || !row.wayfair || row.wayfair.status !== "mapped") return;
    const wfId = String(row.wayfair.id);
    const targetSbId = row.wayfair.mapped_to_id ? String(row.wayfair.mapped_to_id) : "";
    row.wayfair.status = "normal";
    delete row.wayfair.mapped_to_id;
    delete row.wayfair.mapped_to;

    if (targetSbId) {
      const stillMapped = state.rows.some(function (r) {
        return r.wayfair && r.wayfair.status === "mapped" && String(r.wayfair.mapped_to_id || "") === targetSbId;
      });
      if (!stillMapped) {
        for (const r of state.rows) {
          if (r["1sb"] && String(r["1sb"].id) === targetSbId && r["1sb"].status === "mapped") {
            r["1sb"].status = "normal";
          }
        }
      }
    }

    if (isEffectiveGlobalAction("unmap")) {
      state.pendingGlobalOps.push({
        kind: "unmap",
        side: "wayfair",
        attribute_id: wfId,
      });
    }

    saveChangesImmediately();
    renderRows();
  }

  function handleClearMappedSb(sbId) {
    if (!sbId) return;
    if (state.displayFormat === "default") {
      let changed = false;
      for (const r of state.rows) {
        if (r["1sb"] && String(r["1sb"].id) === String(sbId) && r["1sb"].status === "mapped") {
          r["1sb"].status = "normal";
          changed = true;
        }
        if (r.wayfair && r.wayfair.status === "mapped" && String(r.wayfair.mapped_to_id || "") === String(sbId)) {
          r.wayfair.status = "normal";
          delete r.wayfair.mapped_to_id;
          delete r.wayfair.mapped_to;
          changed = true;
        }
      }
      if (changed) {
        if (isEffectiveGlobalAction("unmap")) {
          state.pendingGlobalOps.push({
            kind: "unmap",
            side: "1sb",
            attribute_id: String(sbId),
          });
        }
        saveChangesImmediately();
        renderRows();
      }
      return;
    }

    const groupIndices = getMappedGroupIndices(sbId);
    if (groupIndices.length === 0) return;
    const sbName = getMappedSbName(state.rows[groupIndices[0]]);
    const unmappedRows = [];

    for (let i = groupIndices.length - 1; i >= 0; i -= 1) {
      const idx = groupIndices[i];
      const r = state.rows[idx];
      const wfCell = r.wayfair;
      if (wfCell) {
        wfCell.status = "normal";
        delete wfCell.mapped_to_id;
        delete wfCell.mapped_to;
      }
      state.rows.splice(idx, 1);
      if (wfCell) {
        unmappedRows.unshift({
          position: 0,
          "1sb": null,
          wayfair: wfCell,
          is_mapped: false,
          mapped_1sb_id: null,
          mapped_1sb: null,
        });
      }
    }

    if (sbName) {
      if (unmappedRows.length > 0) {
        unmappedRows[0]["1sb"] = { id: sbId, attribute: sbName, status: "normal" };
      } else {
        unmappedRows.push({
          position: 0,
          "1sb": { id: sbId, attribute: sbName, status: "normal" },
          wayfair: null,
          is_mapped: false,
          mapped_1sb_id: null,
          mapped_1sb: null,
        });
      }
    }

    const insertIdx = getLastMappedRowIdx() + 1;
    state.rows.splice(insertIdx, 0, ...unmappedRows);
    compactUnmappedColumns();
    if (isEffectiveGlobalAction("unmap")) {
      state.pendingGlobalOps.push({
        kind: "unmap",
        side: "1sb",
        attribute_id: String(sbId),
      });
    }
    saveChangesImmediately();
    renderRows();
  }

  function moveMappedGroup(srcIdx, dstIdx) {
    const srcRow = state.rows[srcIdx];
    if (!srcRow || !srcRow.is_mapped) return;
    const mSbId = getMappedSbId(srcRow);
    const groupIndices = getMappedGroupIndices(mSbId);
    if (groupIndices.length === 0 || groupIndices.includes(dstIdx)) return;

    let targetIdx = dstIdx;
    const dstRow = state.rows[dstIdx];
    if (dstRow && dstRow.is_mapped) {
      const dstSbId = getMappedSbId(dstRow);
      const dstGroup = getMappedGroupIndices(dstSbId);
      if (dstGroup.length > 0) {
        targetIdx = dstIdx < groupIndices[0] ? dstGroup[0] : dstGroup[dstGroup.length - 1];
      }
    }

    const firstSrc = groupIndices[0];
    const movingDown = targetIdx > groupIndices[groupIndices.length - 1];
    const groupRows = state.rows.splice(firstSrc, groupIndices.length);

    let insertAt = targetIdx;
    if (movingDown) {
      insertAt = targetIdx - groupIndices.length + 1;
    }
    insertAt = Math.max(0, Math.min(insertAt, state.rows.length));
    state.rows.splice(insertAt, 0, ...groupRows);

    compactUnmappedColumns();
    saveChangesImmediately();
    renderRows();
  }

  function moveSingleAttribute(side, srcIdx, dstIdx) {
    if (srcIdx === dstIdx) return;
    const srcRow = state.rows[srcIdx];
    const dstRow = state.rows[dstIdx];
    if (!srcRow || srcRow.is_mapped || !dstRow || dstRow.is_mapped) return;

    const movingCell = srcRow[side];
    if (!movingCell) return;

    const cells = [];
    let srcPos = -1;
    let dstPos = -1;
    for (let i = 0; i < state.rows.length; i += 1) {
      const r = state.rows[i];
      if (r.is_mapped) continue;
      const c = r[side];
      if (i === srcIdx) {
        srcPos = cells.length;
      }
      if (i === dstIdx && c !== null) {
        dstPos = cells.length;
      }
      if (c !== null) {
        cells.push(c);
      }
    }
    if (srcPos === -1) return;

    cells.splice(srcPos, 1);
    if (dstPos === -1) {
      cells.push(movingCell);
    } else {
      cells.splice(dstPos, 0, movingCell);
    }

    let k = 0;
    for (let i = 0; i < state.rows.length; i += 1) {
      if (state.rows[i].is_mapped) continue;
      state.rows[i][side] = k < cells.length ? cells[k] : null;
      k += 1;
    }

    compactUnmappedColumns();
    saveChangesImmediately();
    renderRows();
  }

  function setPairDropTarget(rowIdx) {
    const key = String(rowIdx);
    const prev = els.gridBody.querySelectorAll(".row-drop-target");
    prev.forEach(function (el) {
      if (el.dataset.rowIdx !== key) {
        el.classList.remove("row-drop-target");
      }
    });
    const targets = els.gridBody.querySelectorAll('.row-cell[data-row-idx="' + key + '"]');
    targets.forEach(function (el) {
      el.classList.add("row-drop-target");
    });
  }

  function buildAttributeCell(rowIdx, side, row, groupCounts) {
    const cellContainer = document.createElement("div");
    const isPairedRowCell = state.displayFormat === "mapped_pair" && row.is_mapped;
    cellContainer.className =
      "row-cell col-" + (side === "1sb" ? "1sb" : "wf") + (isPairedRowCell ? " row-mapped" : "");
    cellContainer.dataset.rowIdx = String(rowIdx);
    cellContainer.dataset.side = side;

    const cellData = row[side];

    cellContainer.addEventListener("dragover", function (e) {
      if (!state.drag) return;
      if (state.drag.kind === "pair") {
        if (state.displayFormat !== "mapped_pair") return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        setPairDropTarget(rowIdx);
        return;
      }
      if (state.drag.side !== side || row.is_mapped) {
        cellContainer.classList.add("cell-drop-forbidden");
        return;
      }
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      cellContainer.classList.add("cell-drop-target");
    });

    cellContainer.addEventListener("dragleave", function (e) {
      if (!cellContainer.contains(e.relatedTarget)) {
        cellContainer.classList.remove("cell-drop-target", "cell-drop-forbidden");
      }
    });

    cellContainer.addEventListener("drop", function (e) {
      if (!state.drag) return;
      if (state.drag.kind === "pair") {
        if (state.displayFormat !== "mapped_pair") return;
        e.preventDefault();
        e.stopPropagation();
        const srcIdx = state.drag.srcIdx;
        state.drag = null;
        stopDragAutoScroll();
        clearDropIndicators();
        moveMappedGroup(srcIdx, rowIdx);
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      const dragInfo = state.drag;
      state.drag = null;
      stopDragAutoScroll();
      clearDropIndicators();
      if (dragInfo.side === side && !row.is_mapped) {
        moveSingleAttribute(side, dragInfo.srcIdx, rowIdx);
      }
    });

    if (!cellData) {
      if (side === "1sb" && row.is_mapped) {
        cellContainer.classList.add("cell-mapped-reference");
        const cont = document.createElement("div");
        cont.className = "mapped-continuation";
        const mSbName = getMappedSbName(row);
        const contText = document.createElement("span");
        contText.className = "mapped-continuation-text";
        contText.textContent = "↳ " + mSbName;
        cont.appendChild(contText);
        cont.title = "Additional Wayfair attribute mapped to " + mSbName;
        cellContainer.appendChild(cont);
        return cellContainer;
      }
      const blank = document.createElement("div");
      blank.className = "blank-slot";
      blank.textContent = "Blank slot";
      cellContainer.appendChild(blank);
      return cellContainer;
    }

    const attrId = cellData.id;
    const isFilteredMode =
      parseSearchTerms(state.filterQuery).length > 0 ||
      hasActiveStatusFilter() ||
      (state.suggestOnSbSelect && Boolean(getSelectedSbFilterLabel()));
    const isWayfairMapped = side === "wayfair" && row.is_mapped;
    const isWfMappedCell = side === "wayfair" && (row.is_mapped || cellData.status === "mapped");
    const isDragDisabled = isWayfairMapped || (isFilteredMode && row.is_mapped);
    const isSelectableSb = side === "1sb" && cellData.status !== "rejected";
    const isSelectableWf = side === "wayfair" && !row.is_mapped && cellData.status === "normal";
    const isSelectedForLink =
      (side === "1sb" && state.selectedLinkSbId === attrId) ||
      (side === "wayfair" && state.selectedLinkWfIds.has(attrId));

    const card = document.createElement("div");
    card.className =
      "attr-card status-" +
      cellData.status +
      (isSelectableSb || isSelectableWf ? " selectable-card" : "") +
      (isSelectedForLink ? " link-selected" : "");

    card.setAttribute("draggable", isDragDisabled ? "false" : "true");

    const toggleSelect = function () {
      if (isSelectableSb) {
        const selectingSb = state.selectedLinkSbId !== attrId;
        state.selectedLinkSbId = selectingSb ? attrId : "";
        if (selectingSb && state.suggestOnSbSelect && state.displayFormat === "mapped_pair") {
          switchDisplayFormatToDefaultInPlace();
          return;
        }
        renderRows();
      } else if (isSelectableWf) {
        if (state.selectedLinkWfIds.has(attrId)) {
          state.selectedLinkWfIds.delete(attrId);
        } else {
          state.selectedLinkWfIds.add(attrId);
        }
        renderRows();
      }
    };

    let leadControl;
    if (isWfMappedCell) {
      const unmapBtn = document.createElement("button");
      unmapBtn.type = "button";
      unmapBtn.className = "attr-unmap-btn";
      unmapBtn.setAttribute("draggable", "false");
      unmapBtn.title = isEffectiveGlobalAction("unmap")
        ? "Unmap this Wayfair attribute from 1SB globally across all categories"
        : "Unmap this Wayfair attribute from 1SB";
      unmapBtn.setAttribute("aria-label", unmapBtn.title);
      unmapBtn.appendChild(createClearIcon());
      unmapBtn.addEventListener("mousedown", function (e) {
        e.stopPropagation();
      });
      unmapBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        if (row.is_mapped) {
          handleClearRow(rowIdx);
        } else {
          handleClearMappedWf(rowIdx);
        }
      });
      leadControl = unmapBtn;
    } else {
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.className = "attr-select-cb";
      checkbox.setAttribute("draggable", "false");
      checkbox.checked = isSelectedForLink;
      checkbox.disabled = !(isSelectableSb || isSelectableWf);
      checkbox.title = isSelectableSb
        ? "Select 1SB attribute to link (one at a time)"
        : isSelectableWf
          ? "Select Wayfair attribute to link (multi-select)"
          : "Cannot select for linking";

      checkbox.addEventListener("mousedown", function (e) {
        e.stopPropagation();
      });
      checkbox.addEventListener("click", function (e) {
        e.stopPropagation();
      });
      checkbox.addEventListener("change", function () {
        toggleSelect();
      });
      leadControl = checkbox;
    }

    card.addEventListener("click", function (e) {
      if (
        e.target &&
        e.target.closest &&
        (e.target.closest(".drag-handle") ||
          e.target.closest(".attr-reject-btn") ||
          e.target.closest(".attr-opts-btn") ||
          e.target.closest(".attr-select-cb") ||
          e.target.closest(".attr-unmap-btn"))
      ) {
        return;
      }
      if (isSelectableSb || isSelectableWf) {
        toggleSelect();
      }
    });

    const dragHandle = document.createElement("span");
    dragHandle.className = "drag-handle" + (isDragDisabled ? " disabled" : "");
    dragHandle.title = isWayfairMapped
      ? "Drag disabled on mapped Wayfair attribute (drag mapped 1SB attribute to move group)"
      : isFilteredMode && row.is_mapped
        ? "Clear search/status filter to reorder mapped groups"
        : row.is_mapped
          ? "Drag mapped 1SB group up or down"
          : "Drag attribute up or down";
    dragHandle.appendChild(createDragIcon());

    const content = document.createElement("div");
    content.className = "attr-content";

    const nameSpan = document.createElement("span");
    nameSpan.className = "attr-name";
    nameSpan.textContent = cellData.attribute;
    const wfMappedTargetName =
      row.is_mapped
        ? getMappedSbName(row)
        : (side === "wayfair" && cellData.status === "mapped" && cellData.mapped_to ? cellData.mapped_to : "");
    nameSpan.title = wfMappedTargetName
      ? cellData.attribute + " (ID: " + attrId + " · Mapped to " + wfMappedTargetName + ")"
      : cellData.attribute + " (ID: " + attrId + ")";
    content.appendChild(nameSpan);

    function createOptionsBadgeBtn(optsCount, sideName, attrId, disabled) {
      const isActive = state.selectedOptionSide === sideName && state.selectedOptionAttrId === attrId;
      const optsBtn = document.createElement("button");
      optsBtn.type = "button";
      optsBtn.setAttribute("draggable", "false");
      optsBtn.className = "attr-meta attr-opts-btn" + (isActive ? " active" : "");
      optsBtn.textContent = optsCount + " opts";
      optsBtn.disabled = Boolean(disabled);
      optsBtn.title = disabled
        ? "No options available for this attribute"
        : "Click to view options in right panel";
      optsBtn.addEventListener("mousedown", function (e) {
        e.stopPropagation();
      });
      optsBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        if (disabled) return;
        state.selectedOptionSide = sideName;
        state.selectedOptionAttrId = attrId;
        state.rightOptionFilter = "";
        state.rightOptionRenderLimit = RIGHT_OPTIONS_PAGE_SIZE;
        saveUserSettings();
        renderRows();
        renderRightPanel();
      });
      return optsBtn;
    }

    if (side === "1sb") {
      const groupCount = groupCounts ? (groupCounts.get(attrId) || 0) : 0;
      const meta = state.sbMeta[attrId];
      if (groupCount > 1 || meta) {
        const metaGroup = document.createElement("div");
        metaGroup.className = "attr-meta-group";
        if (groupCount > 1) {
          const multiBadge = document.createElement("span");
          multiBadge.className = "sb-multi-badge";
          multiBadge.textContent = groupCount + " WF";
          multiBadge.title = "Mapped to " + groupCount + " Wayfair attributes";
          metaGroup.appendChild(multiBadge);
        }
        if (meta) {
          const isLinkMapped = meta.category_attribute_mapped === "Yes";
          const badge = document.createElement("span");
          badge.className = "attr-meta" + (isLinkMapped ? " attr-item-pct-mapped" : "");
          badge.textContent = meta.item_pct + "%";
          badge.title =
            "ID: " + attrId +
            (meta.attribute_code ? " · Code: " + meta.attribute_code : "") +
            " · " + meta.item_count + " items" +
            " · " + (meta.pattern_type || "Option") +
            (meta.layer_navigation ? " · Layer Nav: " + meta.layer_navigation : "") +
            (meta.category_attribute_mapped ? " · Category Link: " + meta.category_attribute_mapped : "");
          metaGroup.appendChild(badge);

          const sbOptCount = meta.options_count || 0;
          metaGroup.appendChild(createOptionsBadgeBtn(sbOptCount, "1sb", attrId, sbOptCount <= 0));
        }
        content.appendChild(metaGroup);
      }
    } else {
      const meta = state.wfMeta[attrId];
      if (meta) {
        const metaGroup = document.createElement("div");
        metaGroup.className = "attr-meta-group";

        if (!row.is_mapped && cellData.status === "mapped" && cellData.mapped_to) {
          const mappedBadge = document.createElement("span");
          mappedBadge.className = "wf-mapped-target-badge";
          mappedBadge.textContent = "↔ " + cellData.mapped_to;
          mappedBadge.title = "Mapped to 1SB: " + cellData.mapped_to;
          metaGroup.appendChild(mappedBadge);
        }

        if (state.selectedWfIds.length > 1 && Array.isArray(meta.source_categories)) {
          const srcBadge = document.createElement("span");
          srcBadge.className = "wf-source-badge";
          srcBadge.textContent = meta.source_categories.length + "/" + state.selectedWfIds.length + " WF";
          srcBadge.title = "Present in: " + meta.source_categories.join(", ");
          metaGroup.appendChild(srcBadge);
        }

        metaGroup.appendChild(createOptionsBadgeBtn(meta.options_count || 0, "wayfair", attrId, false));
        content.appendChild(metaGroup);
      }
    }

    const isMappedCell = row.is_mapped || cellData.status === "mapped";
    const isRejectedCell = cellData.status === "rejected";
    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "attr-reject-btn" + (isRejectedCell ? " is-undo-reject" : "");
    rejectBtn.setAttribute("draggable", "false");
    rejectBtn.disabled = isMappedCell;
    if (isRejectedCell) {
      rejectBtn.title = isEffectiveGlobalAction("unmap")
        ? "Undo rejection globally across all categories"
        : "Undo rejection (restore attribute)";
      rejectBtn.setAttribute("aria-label", rejectBtn.title);
      rejectBtn.appendChild(createClearIcon());
    } else {
      rejectBtn.title = isMappedCell
        ? "Disabled while mapped (unmap first)"
        : isEffectiveGlobalAction("reject")
          ? "Reject attribute globally across all categories"
          : "Reject attribute (move to bottom)";
      rejectBtn.setAttribute("aria-label", rejectBtn.title);
      rejectBtn.appendChild(createCloseIcon());
    }
    rejectBtn.addEventListener("mousedown", function (e) {
      e.stopPropagation();
    });
    rejectBtn.addEventListener("click", function (e) {
      e.stopPropagation();
      if (cellData.status === "rejected") {
        handleUndoRejectAttribute(rowIdx, side);
      } else {
        handleRejectAttribute(rowIdx, side);
      }
    });

    card.addEventListener("dragstart", function (e) {
      if (isDragDisabled) {
        e.preventDefault();
        return;
      }
      if (
        e.target &&
        e.target.closest &&
        (e.target.closest(".attr-reject-btn") ||
          e.target.closest(".attr-opts-btn") ||
          e.target.closest(".attr-select-cb") ||
          e.target.closest(".attr-unmap-btn"))
      ) {
        e.preventDefault();
        return;
      }
      state.drag = row.is_mapped
        ? { kind: "pair", side: null, srcIdx: rowIdx }
        : { kind: "single", side: side, srcIdx: rowIdx };

      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", String(rowIdx));
      state.dragClientY = e.clientY;
      startDragAutoScroll();
      if (row.is_mapped) {
        const mSbId = getMappedSbId(row);
        const grpIndices = mSbId ? getMappedGroupIndices(mSbId) : [rowIdx];
        grpIndices.forEach(function (idx) {
          const matchingCells = els.gridBody.querySelectorAll('.row-cell[data-row-idx="' + idx + '"]');
          matchingCells.forEach(function (c) {
            c.classList.add("dragging-row");
          });
        });
      } else {
        card.classList.add("dragging-card");
      }
    });

    card.addEventListener("dragend", function () {
      state.drag = null;
      stopDragAutoScroll();
      clearDropIndicators();
      const draggingEls = els.gridBody.querySelectorAll(".dragging-card, .dragging-row");
      draggingEls.forEach(function (el) {
        el.classList.remove("dragging-card", "dragging-row");
      });
    });

    card.appendChild(leadControl);
    card.appendChild(dragHandle);
    card.appendChild(content);
    card.appendChild(rejectBtn);
    cellContainer.appendChild(card);
    return cellContainer;
  }

  function parseSearchTerms(rawInput) {
    const trimmed = (rawInput || "").trim().toLowerCase();
    if (!trimmed) return [];
    const parts = trimmed
      .split(",")
      .map(function (part) { return part.trim(); })
      .filter(function (part) { return part.length > 0; });
    if (parts.length === 0 && trimmed.includes(",")) {
      return [","];
    }
    return Array.from(new Set(parts));
  }

  const SB_WF_MATCH_STOPWORDS = new Set([
    "of", "the", "in", "and", "or", "for", "a", "an", "to", "by", "with",
  ]);

  function normalizeMatchToken(tok) {
    let t = tok;
    if (t === "grey") t = "gray";
    else if (t === "aluminium") t = "aluminum";
    if (t.length > 4 && t.endsWith("ies")) t = t.slice(0, -3) + "y";
    else if (t.length > 4 && /(ches|shes|sses|xes|zes)$/.test(t)) t = t.slice(0, -2);
    else if (t.length > 3 && t.endsWith("s") && !/(ss|us|is)$/.test(t)) t = t.slice(0, -1);
    return t;
  }

  function extractNormalizedTokens(text) {
    return (text || "")
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter(Boolean)
      .map(normalizeMatchToken);
  }

  function getSelectedSbFilterLabel() {
    const sbId = state.selectedLinkSbId;
    if (!sbId) return "";
    if (state.sbMeta[sbId] && state.sbMeta[sbId].name) {
      return state.sbMeta[sbId].name;
    }
    for (const row of state.rows) {
      if (row["1sb"] && row["1sb"].id === sbId && row["1sb"].attribute) {
        return row["1sb"].attribute;
      }
    }
    return "";
  }

  function getWfMatchLabel(wfCell) {
    if (!wfCell) return "";
    const wfId = wfCell.id !== undefined && wfCell.id !== null ? String(wfCell.id) : "";
    const meta = wfId ? state.wfMeta[wfId] : null;
    if (meta) {
      const sub = typeof meta.sub_attribute === "string" ? meta.sub_attribute.trim() : "";
      if (sub) return sub;
      const attr = typeof meta.attribute === "string" ? meta.attribute.trim() : "";
      if (attr) return attr;
    }
    const raw = String(wfCell.attribute || "").trim();
    if (raw.includes(">")) {
      const parts = raw.split(">").map(function (p) { return p.trim(); }).filter(Boolean);
      if (parts.length > 0) return parts[parts.length - 1];
    }
    return raw;
  }

  function scoreSbLabelMatchInWayfair(wfLabel, sbLabel) {
    const sbRaw = (sbLabel || "").trim().toLowerCase();
    const wfRaw = (wfLabel || "").trim().toLowerCase();
    if (!sbRaw || !wfRaw) return 0;

    const sbNorm = sbRaw.replace(/[^a-z0-9]+/g, " ").trim();
    const wfNorm = wfRaw.replace(/[^a-z0-9]+/g, " ").trim();
    if (wfRaw === sbRaw || (sbNorm && wfNorm === sbNorm)) return 4;
    if (wfRaw.includes(sbRaw) || (sbNorm && wfNorm.includes(sbNorm))) return 3;

    const allSbTokens = extractNormalizedTokens(sbRaw);
    const meaningfulSbTokens = allSbTokens.filter(function (t) {
      return !SB_WF_MATCH_STOPWORDS.has(t);
    });
    const sbTokens = meaningfulSbTokens.length > 0 ? meaningfulSbTokens : allSbTokens;
    if (sbTokens.length === 0) return 0;

    const wfTokens = extractNormalizedTokens(wfRaw);
    if (wfTokens.length === 0) return 0;

    let matched = 0;
    for (const st of sbTokens) {
      const hit = wfTokens.some(function (wt) {
        return (
          wt === st ||
          (st.length >= 4 && wt.startsWith(st)) ||
          (st.length >= 6 && wt.length >= 6 && st.slice(0, 6) === wt.slice(0, 6))
        );
      });
      if (hit) matched += 1;
    }

    if (matched === 0) return 0;
    if (matched === sbTokens.length) return 2.5;
    return 1 + matched / sbTokens.length;
  }

  function matchesSearchTerms(attrName, searchTerms) {
    if (searchTerms.length === 0) return true;
    const lower = (attrName || "").toLowerCase();
    return searchTerms.some(function (term) {
      return lower.includes(term);
    });
  }

  function hasActiveStatusFilter() {
    return (
      state.selectedStatusFilters.size > 0 &&
      state.selectedStatusFilters.size < STATUS_FILTER_OPTIONS.length
    );
  }

  function matchesCellFilters(cell, searchTerms, useStatusFilter) {
    if (!cell) return false;
    if (useStatusFilter && !state.selectedStatusFilters.has(cell.status)) {
      return false;
    }
    if (searchTerms.length > 0 && !matchesSearchTerms(cell.attribute, searchTerms)) {
      return false;
    }
    return true;
  }

  function updateFilterControls() {
    const hasQuery = state.filterQuery.trim().length > 0;
    els.clearFilterBtn.classList.toggle("hidden", !hasQuery);
  }

  function syncGridHeaderAlignment() {
    if (!els.gridHeader || !els.gridBody) return;
    if (!els.gridBody.classList.contains("paired-scroll-mode")) {
      els.gridHeader.style.paddingRight = "";
      return;
    }
    const scrollbarWidth = Math.max(0, els.gridBody.offsetWidth - els.gridBody.clientWidth);
    els.gridHeader.style.paddingRight = scrollbarWidth > 0 ? scrollbarWidth + "px" : "";
  }

  function showGridEmptyMessage(message) {
    els.gridBody.classList.remove("paired-scroll-mode");
    els.sbGridPane.replaceChildren();
    els.wfGridPane.replaceChildren();
    els.sbGridPane.classList.add("hidden");
    els.wfGridPane.classList.add("hidden");
    els.gridEmptyState.textContent = message;
    els.gridEmptyState.classList.remove("hidden");
    syncGridHeaderAlignment();
  }

  function createPaneEmptyState(message) {
    const empty = document.createElement("div");
    empty.className = "pane-empty-state";
    empty.textContent = message;
    return empty;
  }

  function renderRows() {
    const wasPairedScroll = els.gridBody.classList.contains("paired-scroll-mode");
    const prevSbScrollTop = wasPairedScroll ? els.gridBody.scrollTop : els.sbGridPane.scrollTop;
    const prevWfScrollTop = wasPairedScroll ? els.gridBody.scrollTop : els.wfGridPane.scrollTop;

    updateStats();
    updateSavedMetaDisplay();
    updateWfLink();
    updateLinkButton();

    const searchTerms = parseSearchTerms(state.filterQuery);
    const useSearch = searchTerms.length > 0;
    const useStatusFilter = hasActiveStatusFilter();
    const selectedSbLabel = state.suggestOnSbSelect ? getSelectedSbFilterLabel() : "";
    const hasSbLabelFilter = Boolean(selectedSbLabel);
    const sbSelectionChanged = state.selectedLinkSbId !== state.lastRenderSelectedSbId;
    const suggestFilterChanged =
      hasSbLabelFilter !== state.lastSuggestFilterActive ||
      (hasSbLabelFilter && sbSelectionChanged);
    state.lastRenderSelectedSbId = state.selectedLinkSbId || "";
    state.lastSuggestFilterActive = hasSbLabelFilter;

    updateFilterControls();

    if (!state.selectedSbId) {
      showGridEmptyMessage("Select a 1SB category from the left panel or dropdown to load 1SB and mapped Wayfair attributes.");
      return;
    }

    if (state.rows.length === 0) {
      showGridEmptyMessage("No attributes available for this category selection.");
      return;
    }

    const groupCounts = getMappedGroupCounts();
    const sbFragment = document.createDocumentFragment();
    const wfFragment = document.createDocumentFragment();
    const lastMappedIdx = state.displayFormat === "mapped_pair" ? getLastMappedRowIdx() : -1;

    const includeMappedPairs =
      state.displayFormat === "mapped_pair" &&
      !useSearch &&
      !hasSbLabelFilter &&
      useStatusFilter &&
      state.selectedStatusFilters.has("mapped");

    const needIndependentRows =
      useSearch ||
      hasSbLabelFilter ||
      state.selectedStatusFilters.has("normal") ||
      state.selectedStatusFilters.has("rejected") ||
      (state.displayFormat === "default" && state.selectedStatusFilters.has("mapped"));

    const usePairedScroll =
      state.displayFormat === "mapped_pair" &&
      !useSearch &&
      !hasSbLabelFilter &&
      (!useStatusFilter || (includeMappedPairs && !needIndependentRows));

    let sbItemCount = 0;
    let wfItemCount = 0;

    if (!useSearch && !useStatusFilter) {
      state.rows.forEach(function (row, rowIdx) {
        const includeSbCell =
          row["1sb"] !== null ||
          (state.displayFormat === "mapped_pair" && (row.is_mapped || rowIdx <= lastMappedIdx));
        if (includeSbCell) {
          sbFragment.appendChild(buildAttributeCell(rowIdx, "1sb", row, groupCounts));
          sbItemCount += 1;
        }
      });

      if (hasSbLabelFilter) {
        const wfMatches = [];
        state.rows.forEach(function (row, rowIdx) {
          if (!row.wayfair) return;
          const isMappedToSelected = isWfRowMappedToSb(row, state.selectedLinkSbId);
          const score = scoreSbLabelMatchInWayfair(getWfMatchLabel(row.wayfair), selectedSbLabel);
          if (isMappedToSelected || score > 0) {
            wfMatches.push({
              rowIdx: rowIdx,
              row: row,
              isMappedToSelected: isMappedToSelected,
              score: score,
            });
          }
        });
        wfMatches.sort(function (a, b) {
          if (a.isMappedToSelected !== b.isMappedToSelected) {
            return a.isMappedToSelected ? -1 : 1;
          }
          return b.score - a.score || a.rowIdx - b.rowIdx;
        });
        for (const wfMatch of wfMatches) {
          wfFragment.appendChild(buildAttributeCell(wfMatch.rowIdx, "wayfair", wfMatch.row, groupCounts));
          wfItemCount += 1;
        }
      } else {
        state.rows.forEach(function (row, rowIdx) {
          const includeWfCell =
            row.wayfair !== null ||
            (state.displayFormat === "mapped_pair" && rowIdx <= lastMappedIdx);
          if (includeWfCell) {
            wfFragment.appendChild(buildAttributeCell(rowIdx, "wayfair", row, groupCounts));
            wfItemCount += 1;
          }
        });
      }
    } else {
      if (includeMappedPairs) {
        state.rows.forEach(function (row, rowIdx) {
          if (!row.is_mapped) return;
          sbFragment.appendChild(buildAttributeCell(rowIdx, "1sb", row, groupCounts));
          wfFragment.appendChild(buildAttributeCell(rowIdx, "wayfair", row, groupCounts));
          sbItemCount += 1;
          wfItemCount += 1;
        });
      }

      if (needIndependentRows) {
        const sbMatches = [];
        const wfMatches = [];

        state.rows.forEach(function (row, rowIdx) {
          if (!useSearch && !hasSbLabelFilter && row.is_mapped) {
            return;
          }
          if (matchesCellFilters(row["1sb"], searchTerms, useStatusFilter)) {
            sbMatches.push({ rowIdx: rowIdx, row: row });
          }
          if (matchesCellFilters(row.wayfair, searchTerms, useStatusFilter)) {
            if (!hasSbLabelFilter) {
              wfMatches.push({ rowIdx: rowIdx, row: row, isMappedToSelected: false, score: 0 });
            } else {
              const isMappedToSelected = isWfRowMappedToSb(row, state.selectedLinkSbId);
              const score = scoreSbLabelMatchInWayfair(getWfMatchLabel(row.wayfair), selectedSbLabel);
              if (isMappedToSelected || score > 0) {
                wfMatches.push({
                  rowIdx: rowIdx,
                  row: row,
                  isMappedToSelected: isMappedToSelected,
                  score: score,
                });
              }
            }
          }
        });

        if (hasSbLabelFilter) {
          wfMatches.sort(function (a, b) {
            if (a.isMappedToSelected !== b.isMappedToSelected) {
              return a.isMappedToSelected ? -1 : 1;
            }
            return b.score - a.score || a.rowIdx - b.rowIdx;
          });
        }

        for (const sbMatch of sbMatches) {
          sbFragment.appendChild(buildAttributeCell(sbMatch.rowIdx, "1sb", sbMatch.row, groupCounts));
          sbItemCount += 1;
        }
        for (const wfMatch of wfMatches) {
          wfFragment.appendChild(buildAttributeCell(wfMatch.rowIdx, "wayfair", wfMatch.row, groupCounts));
          wfItemCount += 1;
        }
      }
    }

    if (sbItemCount === 0 && wfItemCount === 0) {
      showGridEmptyMessage("No matching 1SB or Wayfair attributes found.");
      return;
    }

    els.gridEmptyState.classList.add("hidden");
    els.sbGridPane.classList.remove("hidden");
    els.wfGridPane.classList.remove("hidden");
    els.gridBody.classList.toggle("paired-scroll-mode", usePairedScroll);

    els.sbGridPane.replaceChildren(
      sbItemCount > 0 ? sbFragment : createPaneEmptyState("No matching 1SB attributes found.")
    );
    els.wfGridPane.replaceChildren(
      wfItemCount > 0
        ? wfFragment
        : createPaneEmptyState(
            hasSbLabelFilter && !useSearch && !useStatusFilter
              ? "No suggested Wayfair attributes found."
              : "No matching Wayfair attributes found."
          )
    );

    if (usePairedScroll) {
      els.sbGridPane.scrollTop = 0;
      els.wfGridPane.scrollTop = 0;
      els.gridBody.scrollTop = prevSbScrollTop;
    } else {
      els.gridBody.scrollTop = 0;
      els.sbGridPane.scrollTop = prevSbScrollTop;
      els.wfGridPane.scrollTop = suggestFilterChanged ? 0 : prevWfScrollTop;
    }
    syncGridHeaderAlignment();
  }

  async function refreshCategorySummary() {
    const params = new URLSearchParams();
    if (state.selectedPatternTypes.length > 0) {
      params.set("pattern_types", state.selectedPatternTypes.join(","));
    }
    if (state.selectedCategoryLinkAttr) {
      params.set("category_attribute_mapped", state.selectedCategoryLinkAttr);
    }
    if (state.selectedLayerNavigation) {
      params.set("layer_navigation", state.selectedLayerNavigation);
    }
    let res = await fetch("/api/categories?" + params.toString());
    if (!res.ok && params.has("pattern_types")) {
      params.delete("pattern_types");
      state.selectedPatternTypes = [];
      state.draftPatternTypes = [];
      res = await fetch("/api/categories?" + params.toString());
    }
    if (!res.ok) return;
    const data = await res.json();
    state.categories = data.categories || [];
    state.allCategories = data.all_categories || null;
    state.patternTypes = data.pattern_types || state.patternTypes;
    if (Array.isArray(data.selected_pattern_types) && data.selected_pattern_types.length > 0) {
      state.selectedPatternTypes = data.selected_pattern_types;
      state.draftPatternTypes = data.selected_pattern_types.slice();
    }
    if (typeof data.selected_category_attribute_mapped === "string") {
      state.selectedCategoryLinkAttr = data.selected_category_attribute_mapped;
    }
    if (typeof data.selected_layer_navigation === "string") {
      state.selectedLayerNavigation = data.selected_layer_navigation;
    }
    updatePtTriggerLabel();
    renderPtDropdown();
    updateYesNoTriggerLabel(LINK_ATTR_FILTER_CFG);
    renderYesNoDropdown(LINK_ATTR_FILTER_CFG);
    updateYesNoTriggerLabel(LAYER_NAV_FILTER_CFG);
    renderYesNoDropdown(LAYER_NAV_FILTER_CFG);
    renderLeftPanel();
    renderSbDropdown();
    renderWfDropdown();
  }

  async function loadMappingData(sbCategoryId, wfCategoryIdsList) {
    try {
      const params = new URLSearchParams({ sb_category_id: sbCategoryId });
      if (Array.isArray(wfCategoryIdsList) && wfCategoryIdsList.length > 0) {
        for (const wfId of wfCategoryIdsList) {
          params.append("wf_category_id", wfId);
        }
      }
      if (state.selectedPatternTypes.length > 0) {
        params.set("pattern_types", state.selectedPatternTypes.join(","));
      }
      if (state.selectedCategoryLinkAttr) {
        params.set("category_attribute_mapped", state.selectedCategoryLinkAttr);
      }
      if (state.selectedLayerNavigation) {
        params.set("layer_navigation", state.selectedLayerNavigation);
      }
      params.set("display_format", state.displayFormat);
      const res = await fetch("/api/mapping-data?" + params.toString());
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || "Failed to load category attributes.", "error");
        return;
      }

      state.selectedSbId = data.sb_category_id;
      updateGlobalActionTriggerLabel();
      state.selectedSbName = data.sb_category;
      state.mappedWfItems = data.mapped_wayfair_categories || [];
      state.selectedWfIds = data.wf_category_ids || [];
      state.draftWfIds = state.selectedWfIds.slice();
      state.wfUrl = data.wf_url || "";
      state.sbMeta = data.sb_metadata || {};
      state.wfMeta = data.wf_metadata || {};
      state.rows = data.rows || [];
      compactUnmappedColumns();
      state.isSaved = Boolean(data.is_saved);
      state.updatedAt = data.updated_at || null;
      state.selectedOptionSide = "";
      state.selectedOptionAttrId = "";
      state.rightOptionFilter = "";
      state.rightOptionRenderLimit = RIGHT_OPTIONS_PAGE_SIZE;
      state.selectedLinkSbId = "";
      state.lastRenderSelectedSbId = "";
      state.lastSuggestFilterActive = false;
      state.selectedLinkWfIds.clear();
      state.expandedLeftCatId = state.selectedSbId;

      els.sbTriggerText.textContent = state.selectedSbName;
      updateWfTriggerLabel();

      syncUrlParams();
      saveUserSettings();
      renderLeftPanel();
      renderSbDropdown();
      renderWfDropdown();
      els.gridBody.scrollTop = 0;
      els.sbGridPane.scrollTop = 0;
      els.wfGridPane.scrollTop = 0;
      renderRows();
      renderRightPanel();
    } catch (_err) {
      showToast("Network error loading mapping data.", "error");
    }
  }

  async function executeSave() {
    const targetSbId = state.selectedSbId;
    const targetWfIds = state.selectedWfIds.slice();
    const targetPts = state.selectedPatternTypes.slice();
    const targetLinkAttr = state.selectedCategoryLinkAttr;
    const targetLayerNav = state.selectedLayerNavigation;
    if (!targetSbId || targetWfIds.length === 0) {
      return;
    }

    state.saveInFlight = true;
    const globalOps = state.pendingGlobalOps.splice(0);
    const globalEndpointMap = {
      map: "/api/map-global",
      unmap: "/api/unmap-global",
      reject: "/api/reject-global",
    };
    const snapshotRows = state.rows.map(function (r) {
      let wfPayload = null;
      if (r.wayfair) {
        wfPayload = {
          id: r.wayfair.id,
          attribute: r.wayfair.attribute,
          status: r.wayfair.status,
        };
        if (!r.is_mapped && r.wayfair.status === "mapped" && r.wayfair.mapped_to_id) {
          wfPayload.mapped_to_id = r.wayfair.mapped_to_id;
          wfPayload.mapped_to = r.wayfair.mapped_to || "";
        }
      }
      return {
        position: r.position,
        "1sb": r["1sb"] ? { id: r["1sb"].id, attribute: r["1sb"].attribute, status: r["1sb"].status } : null,
        wayfair: wfPayload,
        is_mapped: Boolean(r.is_mapped),
        mapped_1sb_id: r.is_mapped ? getMappedSbId(r) : null,
        mapped_1sb: r.is_mapped ? getMappedSbName(r) : null,
      };
    });

    try {
      const res = await fetch("/api/mapping-data", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sb_category_id: targetSbId,
          wf_category_ids: targetWfIds,
          pattern_types: targetPts,
          category_attribute_mapped: targetLinkAttr,
          layer_navigation: targetLayerNav,
          rows: snapshotRows,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || "Failed to save changes.", "error");
        return;
      }

      for (const op of globalOps) {
        const endpoint = globalEndpointMap[op.kind];
        if (!endpoint) continue;
        try {
          const gRes = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(op),
          });
          if (!gRes.ok) {
            const gErr = await gRes.json().catch(function () { return {}; });
            showToast(gErr.error || "Failed to apply global action.", "error");
          }
        } catch (_gErr) {
          showToast("Network error applying global action.", "error");
        }
      }

      if (state.selectedSbId === targetSbId && arraysEqual(state.selectedWfIds, targetWfIds)) {
        state.isSaved = true;
        state.updatedAt = data.updated_at || null;
        updateSavedMetaDisplay();
      }
      await refreshCategorySummary();
    } catch (_err) {
      showToast("Network error saving changes.", "error");
    } finally {
      state.saveInFlight = false;
      if (state.pendingAutoSave || state.pendingGlobalOps.length > 0) {
        state.pendingAutoSave = false;
        if (state.selectedSbId === targetSbId && arraysEqual(state.selectedWfIds, targetWfIds)) {
          executeSave();
        }
      }
    }
  }

  function triggerAutoSave() {
    if (state.saveInFlight) {
      state.pendingAutoSave = true;
      return;
    }
    executeSave();
  }

  async function reloadWorkspaceAfterBatchChange() {
    await refreshCategorySummary();
    const sbEntry = findSbCategoryObj(state.selectedSbId);
    if (sbEntry) {
      const validSet = new Set(sbEntry.wayfair_categories.map(function (w) { return w.category_id; }));
      const keptWfIds = state.selectedWfIds.filter(function (id) { return validSet.has(id); });
      await loadMappingData(state.selectedSbId, keptWfIds.length > 0 ? keptWfIds : null);
    } else if (state.selectedSbId) {
      state.selectedSbId = "";
      state.selectedSbName = "";
      state.selectedWfIds = [];
      state.draftWfIds = [];
      state.mappedWfItems = [];
      state.wfUrl = "";
      state.rows = [];
      state.isSaved = false;
      state.updatedAt = null;
      state.selectedOptionSide = "";
      state.selectedOptionAttrId = "";
      state.rightOptionFilter = "";
      state.rightOptionRenderLimit = RIGHT_OPTIONS_PAGE_SIZE;
      state.selectedLinkSbId = "";
      state.lastRenderSelectedSbId = "";
      state.lastSuggestFilterActive = false;
      state.selectedLinkWfIds.clear();
      state.expandedLeftCatId = "";
      els.sbTriggerText.textContent = "Select 1SB category...";
      updateWfTriggerLabel();
      syncUrlParams();
      renderLeftPanel();
      renderRows();
      renderRightPanel();
    }
  }

  async function runAutomap() {
    if (!els.automapBtn) return;
    els.automapBtn.disabled = true;
    const prevText = els.automapBtn.textContent;
    els.automapBtn.textContent = "Automapping...";
    try {
      const res = await fetch("/api/automap", { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || "Failed to automap attributes.", "error");
        return;
      }

      await reloadWorkspaceAfterBatchChange();

      const linkedCount = data.linked_attributes || 0;
      const pairsCount = data.updated_pairs || 0;
      if (linkedCount > 0) {
        showToast(
          "Automapped " + linkedCount + " attribute(s) across " + pairsCount + " category pair(s).",
          "success"
        );
      } else {
        showToast("No new same-name unmapped attributes found.", "success");
      }
    } catch (_err) {
      showToast("Network error running automap.", "error");
    } finally {
      els.automapBtn.disabled = false;
      els.automapBtn.textContent = prevText;
    }
  }

  async function syncInputFiles() {
    els.syncBtn.disabled = true;
    try {
      const res = await fetch("/api/sync-inputs", { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || "Failed to sync input files.", "error");
        return;
      }

      await reloadWorkspaceAfterBatchChange();

      const rec = data.reconcile || {};
      const removedCount = Array.isArray(rec.removed_pairs) ? rec.removed_pairs.length : 0;
      showToast(
        "Inputs synced (" + state.categories.length + " mapped 1SB categories" +
          (removedCount > 0 ? ", " + removedCount + " obsolete pairs cleaned" : "") + ").",
        "success"
      );
    } catch (_err) {
      showToast("Network error syncing input files.", "error");
    } finally {
      els.syncBtn.disabled = false;
    }
  }

  async function resetCurrentPair() {
    if (!state.selectedSbId || state.selectedWfIds.length === 0) return;
    try {
      const res = await fetch("/api/mapping-data/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sb_category_id: state.selectedSbId,
          wf_category_ids: state.selectedWfIds,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showToast(data.error || "Failed to reset selection.", "error");
        return;
      }
      await refreshCategorySummary();
      await loadMappingData(state.selectedSbId, state.selectedWfIds);
      showToast("Reset selected categories back to default order.", "success");
    } catch (_err) {
      showToast("Network error resetting selection.", "error");
    }
  }

  function updateSegmentedToggleUI(container, activeValue) {
    if (!container) return;
    const buttons = container.querySelectorAll(".seg-btn");
    buttons.forEach(function (btn) {
      const isActive = btn.dataset.value === activeValue;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));
    });
  }

  function updateSuggestToggleUI() {
    if (!els.sbSuggestToggleBtn) return;
    const enabled = Boolean(state.suggestOnSbSelect);
    els.sbSuggestToggleBtn.classList.toggle("active", enabled);
    els.sbSuggestToggleBtn.setAttribute("aria-pressed", String(enabled));
    els.sbSuggestToggleBtn.textContent = enabled ? "Suggest: On" : "Suggest: Off";
    els.sbSuggestToggleBtn.title = enabled
      ? "Suggestions enabled: selecting a 1SB attribute filters Wayfair attributes to suggested matches"
      : "Suggestions disabled: selecting a 1SB attribute keeps all Wayfair attributes visible";
  }

  function convertRowsToDefaultFormat() {
    const sbCells = [];
    const wfCells = [];
    for (const row of state.rows) {
      if (row["1sb"]) {
        sbCells.push({
          id: row["1sb"].id,
          attribute: row["1sb"].attribute,
          status: row["1sb"].status,
        });
      }
      if (row.wayfair) {
        const wfItem = {
          id: row.wayfair.id,
          attribute: row.wayfair.attribute,
          status: row.wayfair.status,
        };
        if (wfItem.status === "mapped") {
          const mId = row.is_mapped ? getMappedSbId(row) : row.wayfair.mapped_to_id;
          const mName = row.is_mapped ? getMappedSbName(row) : row.wayfair.mapped_to;
          if (mId) {
            wfItem.mapped_to_id = mId;
            wfItem.mapped_to = mName || "";
          }
        }
        wfCells.push(wfItem);
      }
    }
    const maxLen = Math.max(sbCells.length, wfCells.length);
    const out = [];
    for (let i = 0; i < maxLen; i += 1) {
      out.push({
        position: i,
        "1sb": i < sbCells.length ? sbCells[i] : null,
        wayfair: i < wfCells.length ? wfCells[i] : null,
        is_mapped: false,
        mapped_1sb_id: null,
        mapped_1sb: null,
      });
    }
    state.rows = out;
    compactUnmappedColumns();
  }

  function switchDisplayFormatToDefaultInPlace() {
    if (state.displayFormat !== "mapped_pair") {
      renderRows();
      return;
    }
    convertRowsToDefaultFormat();
    state.displayFormat = "default";
    updateSegmentedToggleUI(els.displayFormatToggle, "default");
    syncUrlParams();
    saveUserSettings();
    renderRows();
  }

  function setDisplayFormat(nextFormat) {
    const normalized = nextFormat === "mapped_pair" ? "mapped_pair" : "default";
    if (normalized === state.displayFormat) return;
    state.displayFormat = normalized;
    updateSegmentedToggleUI(els.displayFormatToggle, state.displayFormat);
    syncUrlParams();
    saveUserSettings();
    if (state.selectedSbId) {
      loadMappingData(state.selectedSbId, state.selectedWfIds);
    } else {
      renderRows();
    }
  }

  function bindEvents() {
    els.sbTrigger.addEventListener("click", function (e) {
      e.stopPropagation();
      const isHidden = els.sbDropdown.classList.contains("hidden");
      closeDropdowns(true);
      if (isHidden) {
        els.sbDropdown.classList.remove("hidden");
        els.sbTrigger.setAttribute("aria-expanded", "true");
        els.sbSearchInput.focus();
      }
    });

    els.wfTrigger.addEventListener("click", function (e) {
      e.stopPropagation();
      if (els.wfTrigger.disabled) return;
      const isHidden = els.wfDropdown.classList.contains("hidden");
      closeDropdowns(true);
      if (isHidden) {
        state.draftWfIds = state.selectedWfIds.slice();
        renderWfDropdown();
        els.wfDropdown.classList.remove("hidden");
        els.wfTrigger.setAttribute("aria-expanded", "true");
        els.wfSearchInput.focus();
      }
    });

    els.sbDropdown.addEventListener("click", function (e) { e.stopPropagation(); });
    els.wfDropdown.addEventListener("click", function (e) { e.stopPropagation(); });

    els.wfSelectAllBtn.addEventListener("click", function () {
      const filtered = getFilteredWfCategoryItems();
      if (filtered.length === 0) return;
      state.draftWfIds = filtered.map(function (wf) { return wf.category_id; });
      renderWfDropdown();
    });

    els.wfClearAllBtn.addEventListener("click", function () {
      state.draftWfIds = [];
      renderWfDropdown();
    });

    els.wfApplyBtn.addEventListener("click", function () {
      els.wfDropdown.classList.add("hidden");
      els.wfTrigger.setAttribute("aria-expanded", "false");
      applyDraftWfSelection();
    });

    els.ptTrigger.addEventListener("click", function (e) {
      e.stopPropagation();
      const isHidden = els.ptDropdown.classList.contains("hidden");
      closeDropdowns(true);
      if (isHidden) {
        state.draftPatternTypes = state.selectedPatternTypes.slice();
        renderPtDropdown();
        els.ptDropdown.classList.remove("hidden");
        els.ptTrigger.setAttribute("aria-expanded", "true");
      }
    });

    els.ptDropdown.addEventListener("click", function (e) { e.stopPropagation(); });

    els.ptSelectAllBtn.addEventListener("click", function () {
      state.draftPatternTypes = state.patternTypes.slice();
      renderPtDropdown();
    });

    els.ptOptionOnlyBtn.addEventListener("click", function () {
      state.draftPatternTypes = state.patternTypes.includes("Option") ? ["Option"] : state.patternTypes.slice(0, 1);
      renderPtDropdown();
    });

    els.ptApplyBtn.addEventListener("click", function () {
      els.ptDropdown.classList.add("hidden");
      els.ptTrigger.setAttribute("aria-expanded", "false");
      applyDraftPtSelection();
    });

    function bindYesNoCombo(trigger, dropdown, cfg) {
      trigger.addEventListener("click", function (e) {
        e.stopPropagation();
        const isHidden = dropdown.classList.contains("hidden");
        closeDropdowns(true);
        if (isHidden) {
          renderYesNoDropdown(cfg);
          dropdown.classList.remove("hidden");
          trigger.setAttribute("aria-expanded", "true");
        }
      });
      dropdown.addEventListener("click", function (e) { e.stopPropagation(); });
    }

    bindYesNoCombo(els.linkAttrTrigger, els.linkAttrDropdown, LINK_ATTR_FILTER_CFG);
    bindYesNoCombo(els.layerNavTrigger, els.layerNavDropdown, LAYER_NAV_FILTER_CFG);

    document.addEventListener("click", function () {
      closeDropdowns(true);
    });

    document.addEventListener("dragover", function (e) {
      if (!state.drag) return;
      state.dragClientY = e.clientY;
      const bodyRect = els.gridBody.getBoundingClientRect();
      if (e.clientY < bodyRect.top || e.clientY > bodyRect.bottom) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
      }
    });

    document.addEventListener("drop", function () {
      if (!state.drag) return;
      state.drag = null;
      stopDragAutoScroll();
      clearDropIndicators();
    });

    els.sbSearchInput.addEventListener("input", renderSbDropdown);
    els.wfSearchInput.addEventListener("input", renderWfDropdown);

    els.leftCatSearchInput.addEventListener("input", function () {
      state.leftSearchQuery = els.leftCatSearchInput.value.trim().toLowerCase();
      saveUserSettings(false);
      renderLeftPanel();
    });

    els.attrFilterInput.addEventListener("input", function () {
      state.filterQuery = els.attrFilterInput.value;
      syncUrlParams();
      saveUserSettings(false);
      renderRows();
    });

    els.clearFilterBtn.addEventListener("click", function () {
      els.attrFilterInput.value = "";
      state.filterQuery = "";
      syncUrlParams();
      saveUserSettings();
      renderRows();
      els.attrFilterInput.focus();
    });

    els.statusTrigger.addEventListener("click", function (e) {
      e.stopPropagation();
      const isHidden = els.statusDropdown.classList.contains("hidden");
      closeDropdowns(true);
      if (isHidden) {
        renderStatusDropdown();
        els.statusDropdown.classList.remove("hidden");
        els.statusTrigger.setAttribute("aria-expanded", "true");
      }
    });

    els.statusDropdown.addEventListener("click", function (e) { e.stopPropagation(); });

    els.statusClearBtn.addEventListener("click", function () {
      state.selectedStatusFilters.clear();
      updateStatusTriggerLabel();
      renderStatusDropdown();
      syncUrlParams();
      saveUserSettings();
      if (els.gridBody) els.gridBody.scrollTop = 0;
      if (els.sbGridPane) els.sbGridPane.scrollTop = 0;
      if (els.wfGridPane) els.wfGridPane.scrollTop = 0;
      renderRows();
    });

    els.linkSelectedBtn.addEventListener("click", handleLinkSelected);
    if (els.unmapSelectedBtn) {
      els.unmapSelectedBtn.addEventListener("click", handleUnmapSelected);
    }
    if (els.compareSelectedBtn) {
      els.compareSelectedBtn.addEventListener("click", openCompareModal);
    }

    if (els.compareCloseBtn) {
      els.compareCloseBtn.addEventListener("click", closeCompareModal);
    }
    if (els.compareModal) {
      els.compareModal.addEventListener("click", function (e) {
        if (e.target === els.compareModal) {
          closeCompareModal();
        } else {
          closeDropdowns(false);
        }
      });
    }
    if (els.compareSearchInput) {
      els.compareSearchInput.addEventListener("input", function () {
        state.compare.searchQuery = els.compareSearchInput.value;
        els.compareClearSearchBtn.classList.toggle("hidden", state.compare.searchQuery.trim().length === 0);
        if (state.compare.searchTimerId !== null) {
          window.clearTimeout(state.compare.searchTimerId);
        }
        state.compare.searchTimerId = window.setTimeout(function () {
          state.compare.searchTimerId = null;
          fetchCompareData();
        }, 160);
      });
    }
    if (els.compareClearSearchBtn) {
      els.compareClearSearchBtn.addEventListener("click", function () {
        els.compareSearchInput.value = "";
        state.compare.searchQuery = "";
        if (state.compare.searchTimerId !== null) {
          window.clearTimeout(state.compare.searchTimerId);
          state.compare.searchTimerId = null;
        }
        fetchCompareData();
        els.compareSearchInput.focus();
      });
    }
    if (els.compareWfTrigger) {
      els.compareWfTrigger.addEventListener("click", function (e) {
        e.stopPropagation();
        const isHidden = els.compareWfDropdown.classList.contains("hidden");
        closeDropdowns(false);
        if (isHidden) {
          renderCompareWfDropdown();
          els.compareWfDropdown.classList.remove("hidden");
          els.compareWfTrigger.setAttribute("aria-expanded", "true");
        }
      });
      els.compareWfDropdown.addEventListener("click", function (e) { e.stopPropagation(); });
    }
    if (els.compareWfSelectAllBtn) {
      els.compareWfSelectAllBtn.addEventListener("click", function () {
        state.compare.selectedWfIds = new Set(state.compare.candidates.map(function (c) { return c.id; }));
        updateCompareWfTriggerLabel();
        renderCompareWfDropdown();
        fetchCompareData();
      });
    }
    if (els.compareWfClearBtn) {
      els.compareWfClearBtn.addEventListener("click", function () {
        state.compare.selectedWfIds.clear();
        updateCompareWfTriggerLabel();
        renderCompareWfDropdown();
        fetchCompareData();
      });
    }
    if (els.compareMatchTrigger) {
      els.compareMatchTrigger.addEventListener("click", function (e) {
        e.stopPropagation();
        const isHidden = els.compareMatchDropdown.classList.contains("hidden");
        closeDropdowns(false);
        if (isHidden) {
          renderCompareMatchDropdown();
          els.compareMatchDropdown.classList.remove("hidden");
          els.compareMatchTrigger.setAttribute("aria-expanded", "true");
        }
      });
      els.compareMatchDropdown.addEventListener("click", function (e) { e.stopPropagation(); });
    }
    if (els.compareExportBtn) {
      els.compareExportBtn.addEventListener("click", exportCompareExcel);
    }
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && state.compare.open) {
        closeCompareModal();
      }
    });

    if (els.displayFormatToggle) {
      els.displayFormatToggle.addEventListener("click", function (e) {
        const btn = e.target && e.target.closest ? e.target.closest(".seg-btn") : null;
        if (!btn) return;
        setDisplayFormat(btn.dataset.value);
      });
    }

    if (els.globalActionTrigger) {
      els.globalActionTrigger.addEventListener("click", function (e) {
        e.stopPropagation();
        const isHidden = els.globalActionDropdown.classList.contains("hidden");
        closeDropdowns(true);
        if (isHidden) {
          renderGlobalActionDropdown();
          els.globalActionDropdown.classList.remove("hidden");
          els.globalActionTrigger.setAttribute("aria-expanded", "true");
        }
      });
      els.globalActionDropdown.addEventListener("click", function (e) { e.stopPropagation(); });
    }
    if (els.globalActionSelectAllBtn) {
      els.globalActionSelectAllBtn.addEventListener("click", function () {
        state.selectedGlobalActions = new Set(GLOBAL_ACTION_OPTIONS.map(function (o) { return o.value; }));
        applyGlobalActionsChanged();
      });
    }
    if (els.globalActionClearBtn) {
      els.globalActionClearBtn.addEventListener("click", function () {
        state.selectedGlobalActions.clear();
        applyGlobalActionsChanged();
      });
    }

    els.rightClearBtn.addEventListener("click", function () {
      state.selectedOptionSide = "";
      state.selectedOptionAttrId = "";
      state.rightOptionFilter = "";
      state.rightOptionRenderLimit = RIGHT_OPTIONS_PAGE_SIZE;
      saveUserSettings();
      renderRows();
      renderRightPanel();
    });

    if (els.sbSuggestToggleBtn) {
      els.sbSuggestToggleBtn.addEventListener("click", function () {
        state.suggestOnSbSelect = !state.suggestOnSbSelect;
        updateSuggestToggleUI();
        saveUserSettings();
        renderRows();
      });
    }

    if (els.automapBtn) {
      els.automapBtn.addEventListener("click", runAutomap);
    }
    els.syncBtn.addEventListener("click", syncInputFiles);

    els.resetBtn.addEventListener("click", function () {
      if (!state.isSaved) return;
      if (state.selectedSbId === ALL_CATEGORIES_ID) {
        const isAllWf = state.selectedWfIds.length >= state.mappedWfItems.length;
        const msg = isAllWf
          ? "WARNING: You are in 'All Categories' mode. This will permanently delete ALL saved mappings, rejections (including global rejections), and custom positions for ALL 1SB and Wayfair categories. This cannot be undone."
          : "WARNING: You are in 'All Categories' mode. This will permanently delete saved mappings, rejections, and custom positions across all " + state.selectedWfIds.length + " selected Wayfair categories. This cannot be undone.";
        openConfirmModal("Warning: Reset All Categories", msg, resetCurrentPair);
        return;
      }
      openConfirmModal(
        "Reset Saved Mapping",
        "Remove all saved mappings, rejections, and custom positions for the selected categories?",
        resetCurrentPair
      );
    });

    els.modalCancelBtn.addEventListener("click", closeConfirmModal);
    els.modalConfirmBtn.addEventListener("click", function () {
      const fn = state.pendingConfirmAction;
      closeConfirmModal();
      if (typeof fn === "function") fn();
    });

    function bindPaneDropFallback(paneEl, side) {
      if (!paneEl) return;
      paneEl.addEventListener("dragover", function (e) {
        if (!state.drag || state.drag.kind !== "single" || state.drag.side !== side) return;
        if (e.target !== paneEl) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
      });
      paneEl.addEventListener("drop", function (e) {
        if (!state.drag || state.drag.kind !== "single" || state.drag.side !== side) return;
        if (e.target !== paneEl) return;
        e.preventDefault();
        const srcIdx = state.drag.srcIdx;
        state.drag = null;
        stopDragAutoScroll();
        clearDropIndicators();
        let lastUnmappedIdx = -1;
        for (let i = state.rows.length - 1; i >= 0; i -= 1) {
          if (!state.rows[i].is_mapped && state.rows[i][side] !== null) {
            lastUnmappedIdx = i;
            break;
          }
        }
        if (lastUnmappedIdx !== -1 && lastUnmappedIdx !== srcIdx) {
          moveSingleAttribute(side, srcIdx, lastUnmappedIdx);
        }
      });
    }

    bindPaneDropFallback(els.sbGridPane, "1sb");
    bindPaneDropFallback(els.wfGridPane, "wayfair");
    window.addEventListener("resize", syncGridHeaderAlignment);
  }

  async function init() {
    bindEvents();

    const params = new URLSearchParams(window.location.search);
    const saved = await fetchUserSettings();

    if (params.has("pattern_type")) {
      const parsedPts = (params.get("pattern_type") || "").split(",").map(function (s) { return s.trim(); }).filter(Boolean);
      if (parsedPts.length > 0) {
        state.selectedPatternTypes = parsedPts;
        state.draftPatternTypes = parsedPts.slice();
      }
    } else if (Array.isArray(saved.selectedPatternTypes) && saved.selectedPatternTypes.length > 0) {
      state.selectedPatternTypes = saved.selectedPatternTypes.slice();
      state.draftPatternTypes = saved.selectedPatternTypes.slice();
    }

    function restoreYesNoSetting(paramName, savedKey, cfg) {
      if (params.has(paramName)) {
        const rawParam = (params.get(paramName) || "").trim().toLowerCase();
        state[cfg.stateKey] = rawParam === "yes" ? "Yes" : (rawParam === "no" ? "No" : "");
      } else if (saved[savedKey] === "Yes" || saved[savedKey] === "No") {
        state[cfg.stateKey] = saved[savedKey];
      }
      updateYesNoTriggerLabel(cfg);
      renderYesNoDropdown(cfg);
    }

    restoreYesNoSetting("category_attribute_mapped", "selectedCategoryLinkAttr", LINK_ATTR_FILTER_CFG);
    restoreYesNoSetting("layer_navigation", "selectedLayerNavigation", LAYER_NAV_FILTER_CFG);

    if (params.has("display_format")) {
      const dfParam = (params.get("display_format") || "").trim().toLowerCase();
      state.displayFormat = dfParam === "mapped_pair" ? "mapped_pair" : "default";
    } else {
      state.displayFormat = saved.displayFormat === "mapped_pair" ? "mapped_pair" : "default";
    }

    const allowedGlobalActions = new Set(GLOBAL_ACTION_OPTIONS.map(function (o) { return o.value; }));
    state.selectedGlobalActions.clear();
    if (params.has("global_actions")) {
      const rawActs = (params.get("global_actions") || "")
        .split(",")
        .map(function (s) { return s.trim().toLowerCase(); });
      for (const act of rawActs) {
        if (allowedGlobalActions.has(act)) {
          state.selectedGlobalActions.add(act);
        }
      }
    } else if (params.has("reject_globally")) {
      if (params.get("reject_globally") !== "0") {
        state.selectedGlobalActions.add("reject");
      }
    } else if (Array.isArray(saved.selectedGlobalActions)) {
      for (const act of saved.selectedGlobalActions) {
        const low = String(act || "").trim().toLowerCase();
        if (allowedGlobalActions.has(low)) {
          state.selectedGlobalActions.add(low);
        }
      }
    } else if (typeof saved.rejectGlobally === "boolean") {
      if (saved.rejectGlobally) {
        state.selectedGlobalActions.add("reject");
      }
    } else {
      state.selectedGlobalActions.add("reject");
    }
    if (typeof saved.suggestOnSbSelect === "boolean") {
      state.suggestOnSbSelect = saved.suggestOnSbSelect;
    }
    updateSuggestToggleUI();

    updateSegmentedToggleUI(els.displayFormatToggle, state.displayFormat);
    updateGlobalActionTriggerLabel();
    renderGlobalActionDropdown();

    const allowedStatuses = new Set(STATUS_FILTER_OPTIONS.map(function (o) { return o.value; }));
    const rawStatuses = params.has("status")
      ? (params.get("status") || "").split(",").map(function (s) { return s.trim().toLowerCase(); })
      : (Array.isArray(saved.selectedStatusFilters) ? saved.selectedStatusFilters : []);
    for (const st of rawStatuses) {
      if (allowedStatuses.has(st)) {
        state.selectedStatusFilters.add(st);
      }
    }
    updateStatusTriggerLabel();
    renderStatusDropdown();

    const restoredFilter = params.has("find")
      ? (params.get("find") || "")
      : (typeof saved.filterQuery === "string" ? saved.filterQuery : "");
    state.filterQuery = restoredFilter;
    els.attrFilterInput.value = restoredFilter;

    if (typeof saved.leftSearchRaw === "string") {
      els.leftCatSearchInput.value = saved.leftSearchRaw;
      state.leftSearchQuery = saved.leftSearchRaw.trim().toLowerCase();
    }

    await refreshCategorySummary();

    const initialSbParam = (params.get("category") || "").trim() || (typeof saved.selectedSbId === "string" ? saved.selectedSbId : "");
    const matchedCat = initialSbParam ? findSbCategoryObj(initialSbParam) : null;

    if (matchedCat) {
      const rawWfArgs = params.has("wayfair")
        ? params.getAll("wayfair").map(function (s) { return s.trim(); }).filter(Boolean)
        : (Array.isArray(saved.selectedWfIds) ? saved.selectedWfIds.map(function (s) { return String(s).trim(); }).filter(Boolean) : []);
      let initialWfIds = null;
      if (rawWfArgs.length > 0) {
        const resolved = [];
        for (const arg of rawWfArgs) {
          const foundWf = matchedCat.wayfair_categories.find(function (w) {
            return w.category_id === arg || w.name === arg;
          });
          if (foundWf && !resolved.includes(foundWf.category_id)) {
            resolved.push(foundWf.category_id);
          }
        }
        if (resolved.length > 0) {
          initialWfIds = resolved;
        }
      }
      const restoredOptSide = saved.selectedOptionSide === "1sb" || saved.selectedOptionSide === "wayfair"
        ? saved.selectedOptionSide
        : "";
      const restoredOptId = typeof saved.selectedOptionAttrId === "string" ? saved.selectedOptionAttrId : "";
      const restoredOptFilter = typeof saved.rightOptionFilter === "string" ? saved.rightOptionFilter : "";
      const hasSavedExpanded = typeof saved.expandedLeftCatId === "string" && saved.selectedSbId === matchedCat.category_id;
      const targetExpanded = hasSavedExpanded ? saved.expandedLeftCatId : matchedCat.category_id;

      await loadMappingData(matchedCat.category_id, initialWfIds);

      let needSideRender = false;
      if (state.expandedLeftCatId !== targetExpanded) {
        state.expandedLeftCatId = targetExpanded;
        renderLeftPanel();
      }
      if (restoredOptId) {
        const effSide = restoredOptSide || (state.wfMeta[restoredOptId] ? "wayfair" : (state.sbMeta[restoredOptId] ? "1sb" : ""));
        if (
          (effSide === "1sb" && state.sbMeta[restoredOptId] && (state.sbMeta[restoredOptId].options_count || 0) > 0) ||
          (effSide === "wayfair" && state.wfMeta[restoredOptId])
        ) {
          state.selectedOptionSide = effSide;
          state.selectedOptionAttrId = restoredOptId;
          state.rightOptionFilter = restoredOptFilter;
          needSideRender = true;
        }
      }
      if (needSideRender) {
        renderRows();
        renderRightPanel();
      }
      syncUrlParams();
      saveUserSettings();
    } else {
      syncUrlParams();
      saveUserSettings();
      renderRows();
      renderRightPanel();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
