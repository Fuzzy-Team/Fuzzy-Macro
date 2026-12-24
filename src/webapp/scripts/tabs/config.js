/*
=============================================
Config Tab
=============================================
*/

async function switchConfigTab(target) {
  setActiveSubtab("activeConfigSubtab", target.id);
  Array.from(document.getElementsByClassName("config-tab-item")).forEach(
    (x) => {
      x.classList.remove("active");
      document.getElementById(x.id.split("-")[1]).style.display = "none";
    }
  );
  target.classList.add("active");
  const showElement = document.getElementById(target.id.split("-")[1]);
  showElement.style.display = "block";
  showElement.scrollTo(0, 0);
  if (target.id === "setting-taskrules") await loadTaskRules();
  if (target.id === "setting-profiles" && typeof loadProfiles === "function") {
    await loadProfiles();
  }
}

async function loadConfig() {
  const settings = await loadAllSettings();
  setDropdownData("hidden_patterns", await eel.getPatterns()());
  // only macOS can list installed fonts, so the Font row is hidden (and not searchable) elsewhere
  const fonts = await eel.getSystemFonts()();
  setDropdownData("gui_font", [{ label: "Default (Poppins)", value: "default" }, ...fonts]);
  document.getElementById("gui_font").closest("form").style.display = fonts.length ? "flex" : "none";
  loadInputs(settings);
  updateDiscordUniversalRouteText();
  const sessionLength = document.getElementById("diagnostics_minutes");
  if (getDropdownValue(sessionLength) === "none") setDropdownValue(sessionLength, "");
  refreshDiagnostics();
  await loadModelStatus();
  resumeModelDownload();

  // Restore active subtab
  // a remembered sub-tab that no longer exists (the old Stream tab) opens the first one
  switchConfigTab(
    document.getElementById(getActiveSubtab("activeConfigSubtab", "setting-bss")) ||
      document.getElementById("setting-bss")
  );

  // Initialize drag and drop for priority list
  initializeDragAndDrop();

  initializePrioritySearch();

  initializeQuickActions();
}

async function savePatternSelectorSetting(ele) {
  await saveSetting(ele, "general");
  await loadGatherPatterns();
  showGatherPatternOptions(getSelectedGatherPattern());
}

//the page address picks the navigation (see index.html), so reload into the other one
async function saveTopNav(ele) {
  await saveSetting(ele, "general");
  location.href = location.pathname + (ele.checked ? "?nav=top" : "");
}

//Sprinkler and item slots: Config > Bee Swarm with the sidebar, Boost > Hotbar with the top bar
function hotbarItemSettings() {
  return [
    {
      id: "sprinkler_type",
      title: "Sprinkler Type",
      desc: "The type of sprinkler that you use",
      type: { name: "dropdown", data: ["Basic", "Silver", "Golden", "Diamond", "Saturator"], triggerFunction: saveGeneralTriggerFunction },
    },
    {
      id: "spread_sprinklers",
      title: "Spread Out Sprinklers",
      desc: "Place Silver, Golden and Diamond sprinklers across the field when gathering. When off, they are all placed in one spot",
      type: { name: "checkbox", triggerFunction: saveGeneralTriggerFunction },
    },
    {
      id: "sprinkler_spacing",
      title: "Sprinkler Spacing (studs)",
      desc: "With Spread Out Sprinklers on: studs between Silver, Golden and Diamond sprinklers, placed around the start location. Set to 0 to spread them across the whole field",
      type: { name: "textbox", inputType: "int", inputLimit: 3, triggerFunction: saveGeneralTriggerFunction },
    },
    {
      id: "sprinkler_slot",
      title: "Sprinkler Slot",
      desc: "The hotbar slot of the sprinkler",
      type: { name: "dropdown", data: [1, 2, 3, 4, 5, 6], triggerFunction: saveGeneralTriggerFunction },
    },
    {
      id: "goo_slot",
      title: "Gumdrop Slot",
      desc: "The hotbar slot of your gumdrops, used for goo in fields, goo quests, and the glue dispenser",
      type: { name: "dropdown", data: [1, 2, 3, 4, 5, 6, 7], triggerFunction: saveGeneralTriggerFunction },
    },
    {
      id: "glitter_slot",
      title: "Glitter Slot",
      desc: "The hotbar slot of your Glitter, used by field booster extending. Set to 0 to find Glitter in the inventory. Auto Field Boost and alts have their own Glitter slots.",
      type: { name: "dropdown", data: [0, 1, 2, 3, 4, 5, 6, 7], triggerFunction: saveGeneralTriggerFunction },
    },
  ];
}

function formatModelSize(sizeBytes) {
  if (!sizeBytes) return "";
  return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
}

const MODEL_PRESENTATION = {
  "token_detection_standard.mlmodelc": { group: "Standard", label: "Token Detection" },
  "sprinkler_detection_standard.mlmodelc": { group: "Standard", label: "Sprinkler Detection" },
  "bloom_detection_standard.mlmodelc": { group: "Standard", label: "Bloom Detection" },
  "bloom_detection_light.mlmodelc": { group: "Small", label: "Bloom Detection" },
  "bloom_detection_mini.mlmodelc": { group: "Mini", label: "Bloom Detection" },
  "vicious_bee.onnx": { group: "Vicious Bee", label: "Vicious Bee Detection" },
  "token_detection_standard.onnx": { group: "Standard", label: "Token Detection" },
  "sprinkler_detection_standard.onnx": { group: "Standard", label: "Sprinkler Detection" },
  "bloom_detection_standard.onnx": { group: "Standard", label: "Bloom Detection" },
  "bloom_detection_light.onnx": { group: "Small", label: "Bloom Detection" },
  "bloom_detection_mini.onnx": { group: "Mini", label: "Bloom Detection" },
};
const MODEL_GROUP_ORDER = ["Standard", "Small", "Mini", "Vicious Bee"];

function getModelPresentation(model) {
  return MODEL_PRESENTATION[model.name] || { group: "Other", label: "AI Model" };
}

function setModelDownloadStatus(message, isError = false) {
  const status = document.getElementById("model-download-status");
  if (!status) return;
  status.textContent = message;
  status.classList.toggle("error", isError);
}

function setModelDownloadSummary(message) {
  const summary = document.getElementById("model-download-summary");
  if (summary) summary.textContent = message;
}

function setModelDownloadButtonsDisabled(disabled) {
  document.querySelectorAll("#download-missing-models-button, .download-model-button").forEach((button) => {
    button.classList.toggle("disabled", disabled);
    button.style.pointerEvents = disabled ? "none" : "";
    button.setAttribute("aria-disabled", String(disabled));
  });
}

async function loadModelStatus() {
  const list = document.getElementById("model-download-list");
  if (!list || !window.eel || typeof eel.getModelStatus !== "function") return;

  try {
    const result = await eel.getModelStatus()();
    const models = result?.models || [];
    const missingCount = models.filter((model) => !model.installed).length;
    const statusMessage = missingCount
      ? `${missingCount} model${missingCount === 1 ? "" : "s"} missing.`
      : "All supported models are installed.";
    // A download owns the status line and must not have its per-model buttons
    // re-enabled by a list refresh (for example when the profile switches).
    const inFlight = modelDownloadInFlight;
    if (!inFlight) setModelDownloadStatus(statusMessage);
    setModelDownloadSummary(missingCount ? `${missingCount} missing` : "All installed");
    list.replaceChildren();
    const modelsByGroup = models.reduce((groups, model) => {
      const presentation = getModelPresentation(model);
      groups[presentation.group] ||= [];
      groups[presentation.group].push({ ...model, presentation });
      return groups;
    }, {});
    const groups = [...MODEL_GROUP_ORDER, ...Object.keys(modelsByGroup).filter((group) => !MODEL_GROUP_ORDER.includes(group))];

    groups.forEach((group) => {
      const groupModels = modelsByGroup[group];
      if (!groupModels?.length) return;
      const section = document.createElement("section");
      section.className = "model-download-group";
      const heading = document.createElement("h3");
      heading.textContent = `${group} Models`;
      section.appendChild(heading);

      groupModels.forEach((model) => {
        const row = document.createElement("div");
        row.className = "model-download-row";

        const details = document.createElement("div");
        const name = document.createElement("strong");
        name.textContent = model.presentation.label;
        const availability = document.createElement("span");
        availability.className = `model-availability ${model.installed ? "installed" : "missing"}`;
        availability.textContent = model.installed
          ? `Installed${formatModelSize(model.size_bytes) ? ` · ${formatModelSize(model.size_bytes)}` : ""}`
          : "Missing";
        details.append(name, availability);
        row.appendChild(details);

        if (!model.installed) {
          const button = document.createElement("button");
          button.className = "purple-button download-model-button";
          button.type = "button";
          button.textContent = "Download";
          button.addEventListener("click", () => downloadMissingModels([model.name]));
          row.appendChild(button);
        }
        section.appendChild(row);
      });
      list.appendChild(section);
    });
    if (inFlight) setModelDownloadButtonsDisabled(true);
  } catch (error) {
    console.error("Could not load model status:", error);
    if (!modelDownloadInFlight) {
      setModelDownloadStatus("Could not check installed models.", true);
      setModelDownloadSummary("Unavailable");
    }
  }
}

let modelDownloadInFlight = false;

async function waitForModelDownload() {
  if (!window.eel || typeof eel.getModelDownloadStatus !== "function") return null;
  while (true) {
    let status = null;
    try {
      status = await eel.getModelDownloadStatus()();
    } catch (error) {
      console.error("Could not read model download status:", error);
      return null;
    }
    if (!status) return null;
    if (!status.running) return status.result;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}

async function applyModelDownloadResult(result) {
  if (!result) {
    setModelDownloadStatus("The model download stopped before it reported a result.", true);
    return;
  }
  if (!result.ok) {
    setModelDownloadStatus(
      result.failures ? "Some models could not be downloaded. Check your internet connection and try again." : (result.message || "Could not download models."),
      true
    );
    return;
  }
  setModelDownloadStatus(result.message || "Model download complete.");
  await loadModelStatus();
}

async function downloadMissingModels(modelNames = null) {
  if (!window.eel || typeof eel.downloadMissingModels !== "function") return;
  if (modelDownloadInFlight) return;
  modelDownloadInFlight = true;
  setModelDownloadButtonsDisabled(true);
  setModelDownloadStatus("Starting model download…");

  try {
    const start = await eel.downloadMissingModels(modelNames)();
    if (!start?.ok) {
      setModelDownloadStatus(start?.message || "Could not start the model download.", true);
      return;
    }
    setModelDownloadStatus("Downloading models… This can take a few minutes.");
    scheduleModelDownloadPoll(0);
    const result = await waitForModelDownload();
    await applyModelDownloadResult(result);
  } catch (error) {
    console.error("Could not download models:", error);
    setModelDownloadStatus(`Could not download models: ${error}`, true);
  } finally {
    modelDownloadInFlight = false;
    setModelDownloadButtonsDisabled(false);
  }
}

async function resumeModelDownload() {
  if (!window.eel || typeof eel.getModelDownloadStatus !== "function") return;
  if (modelDownloadInFlight) return;

  modelDownloadInFlight = true;
  let status = null;
  try {
    status = await eel.getModelDownloadStatus()();
  } catch (error) {
    console.error("Could not read model download status:", error);
  }
  if (!status?.running) {
    modelDownloadInFlight = false;
    setModelDownloadButtonsDisabled(false);
    return;
  }

  try {
    setModelDownloadButtonsDisabled(true);
    setModelDownloadStatus("Downloading models… This can take a few minutes.");
    await applyModelDownloadResult(await waitForModelDownload());
  } finally {
    modelDownloadInFlight = false;
    setModelDownloadButtonsDisabled(false);
  }
}

const FALLBACK_PRIVATE_SERVER_KEYS = [
  "fallback_private_server_link_1",
  "fallback_private_server_link_2",
  "fallback_private_server_link_3",
];

async function openFallbackPrivateServersPopup() {
  const modal = document.getElementById("fallback-private-servers-modal");
  if (!modal) return;

  const settings = await loadAllSettings();
  FALLBACK_PRIVATE_SERVER_KEYS.forEach((key) => {
    const input = document.getElementById(key);
    if (input) input.value = settings[key] || "";
  });
  modal.style.display = "flex";
}

function closeFallbackPrivateServersPopup() {
  const modal = document.getElementById("fallback-private-servers-modal");
  if (modal) modal.style.display = "none";
}

async function saveFallbackPrivateServersPopup() {
  for (const key of FALLBACK_PRIVATE_SERVER_KEYS) {
    const input = document.getElementById(key);
    if (input) await saveSetting(input, "general");
  }
  closeFallbackPrivateServersPopup();
}

$(document)
  .on("click", "#manage-fallback-private-servers-button", (event) => {
    event.preventDefault();
    openFallbackPrivateServersPopup();
  })
  .on("click", "#cancel-fallback-private-servers-button", (event) => {
    event.preventDefault();
    closeFallbackPrivateServersPopup();
  })
  .on("click", "#save-fallback-private-servers-button", async (event) => {
    event.preventDefault();
    await saveFallbackPrivateServersPopup();
  })
  .on("click", "#fallback-private-servers-modal", function (event) {
    if (event.target === this) closeFallbackPrivateServersPopup();
  });

function initializeDragAndDrop() {
  const dragContainers = document.querySelectorAll(".drag-list-container");

  dragContainers.forEach((container) => {
    if (container.dataset.dndInitialized === "true") return;
    container.dataset.dndInitialized = "true";

    let draggedElement = null;

    container.addEventListener("dragstart", (e) => {
      draggedElement = e.target.closest(".drag-item");
      if (!draggedElement) {
        e.preventDefault();
        draggedElement = null;
        return;
      }
      draggedElement.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/html", draggedElement.outerHTML);
    });

    container.addEventListener("dragend", (e) => {
      if (draggedElement) {
        draggedElement.classList.remove("dragging");
        draggedElement = null;
        saveDragOrder(container);
      }
    });

    container.addEventListener("dragover", (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";

      const draggable = container.querySelector(".dragging");
      if (!draggable) return;

      const afterElement = getDragAfterElement(container, e.clientY);
      if (afterElement == null) {
        // Below every visible row: land right after the last visible
        // one, so rows hidden by the search box keep their place below it.
        const visible = getDragElements(container);
        const last = visible[visible.length - 1];
        if (last && last.nextSibling) {
          container.insertBefore(draggable, last.nextSibling);
        } else {
          container.appendChild(draggable);
        }
      } else {
        container.insertBefore(draggable, afterElement);
      }
    });

    container.addEventListener("dragenter", (e) => {
      e.preventDefault();
    });

    container.addEventListener("drop", (e) => {
      e.preventDefault();
    });
  });
}

// Visible drag targets in DOM order.
function getDragElements(container) {
  return [...container.querySelectorAll(".drag-item:not(.dragging)")].filter(
    (element) => element.style.display !== "none"
  );
}

function getDragAfterElement(container, y) {
  const draggableElements = getDragElements(container);

  return draggableElements.reduce(
    (closest, child) => {
      const box = child.getBoundingClientRect();
      const offset = y - box.top - box.height / 2;

      if (offset < 0 && offset > closest.offset) {
        return { offset: offset, element: child };
      } else {
        return closest;
      }
    },
    { offset: Number.NEGATIVE_INFINITY }
  ).element;
}

function saveDragOrder(container) {
  const order =
    typeof buildPriorityOrderFromContainer === "function"
      ? buildPriorityOrderFromContainer(container)
      : Array.from(container.querySelectorAll(".drag-item[data-id]")).map(
          (item) => item.dataset.id
        );

  const data = { task_priority_order: order };
  eel.saveDictProfileSettings(data);
  updatePriorityMeta();
}

function initializePrioritySearch() {
  const searchInput = document.getElementById("priority-search-input");
  if (!searchInput) return;

    // Remove any existing event listener to prevent duplicates
    const newSearchInput = searchInput.cloneNode(true);
    searchInput.parentNode.replaceChild(newSearchInput, searchInput);
  
    newSearchInput.addEventListener("input", (e) => {
      const searchTerm = e.target.value.toLowerCase().trim();
      const container = document.getElementById("task_priority_order-container");
    if (!container) return;

    const items = container.querySelectorAll(".drag-item");
    items.forEach((item) => {
      const text =
        item.querySelector(".drag-text")?.textContent.toLowerCase() || "";
      const chip =
        item.querySelector(".category-badge")?.textContent.toLowerCase() || "";
      if (
        searchTerm === "" ||
        text.includes(searchTerm) ||
        chip.includes(searchTerm)
      ) {
          item.style.display = "";
      } else {
          item.style.display = "none";
      }
    });
    const emptyNote = document.getElementById("priority-empty-filter");
    if (emptyNote) {
      emptyNote.hidden = items.length === 0 || searchTerm === "" || [...items].some((item) => item.style.display !== "none");
    }
  });
}

let priorityQuickActionsInitialized = false;

function initializeQuickActions() {
  if (priorityQuickActionsInitialized) return;
  priorityQuickActionsInitialized = true;

  document.addEventListener("click", (e) => {
    if (e.target.classList.contains("move-to-top")) {
      const item = e.target.closest(".drag-item");
      const container = item?.parentElement;
      if (!container || !item) {
        return;
      }
      container.insertBefore(item, container.firstElementChild);
      saveDragOrder(container);
    }

    if (e.target.classList.contains("move-to-bottom")) {
      const item = e.target.closest(".drag-item");
      const container = item?.parentElement;
      if (!container || !item) {
        return;
      }
      container.appendChild(item);
      saveDragOrder(container);
    }
  });
}

async function resetTaskPriorities() {
  const confirmReset = confirm(
    "Are you sure you want to reset task priorities to default values? This action cannot be undone."
  );
  if (!confirmReset) return;

  try {
    const success = await eel.resetTaskPrioritiesToDefault()();
    if (!success) {
      alert("Failed to reset task priorities. Default order may be missing.");
      return;
    }

    const settings = await loadAllSettings();
    loadInputs(settings);
    updateDiscordUniversalRouteText();
    if (typeof loadTasks === "function") {
      await loadTasks();
    }
    initializePrioritySearch();
    alert("Successfully reset task priorities to defaults.");
  } catch (error) {
    console.error("Error resetting task priorities:", error);
    alert("An error occurred while resetting task priorities.");
  }
}

$("#config-placeholder")
  .load("../htmlImports/tabs/config.html", loadConfig) //load config tab
  .on("click", ".config-tab-item", (event) =>
    switchConfigTab(event.currentTarget)
  ) //navigate between sub-tabs
  .on("click", "#reset-task-priorities-button", (event) => {
    event.preventDefault();
    resetTaskPriorities();
  });

/*
=============================================
Profiles subtab logic
=============================================
*/

let profileStatusTimer = null;
let pendingDuplicateSource = "";
let pendingDeleteProfile = "";
let profileLastFocus = null;
let profileModalSubmitting = false;
let activeProfileModal = null;
const profileModalInertEls = [];
let loadedProfilesCache = [];
let loadedCurrentProfile = "";

function setProfileModalInert(modal) {
  activeProfileModal = modal;
  for (let node = modal; node !== document.body && node.parentElement; node = node.parentElement) {
    for (const sibling of node.parentElement.children) {
      if (sibling === node || sibling.inert || sibling.tagName === "SCRIPT" || sibling.tagName === "STYLE") continue;
      sibling.inert = true;
      profileModalInertEls.push(sibling);
    }
  }
}

function clearProfileModalInert(modal) {
  if (activeProfileModal !== modal) return;
  for (const el of profileModalInertEls) el.inert = false;
  profileModalInertEls.length = 0;
  activeProfileModal = null;
}

function updateProfileNameHint(inputEl, hintEl) {
  if (!inputEl || !hintEl) return;
  const trimmed = inputEl.value.trim();
  const normalized = trimmed.replace(/ /g, "_").toLowerCase();
  if (trimmed && normalized !== trimmed) {
    hintEl.textContent = `Saved as "${normalized}"`;
  } else {
    hintEl.textContent = "";
  }
}

function shakeProfileInput(inputEl) {
  if (!inputEl) return;
  inputEl.classList.remove("is-invalid");
  // Force reflow so repeated invalid submits replay the shake
  void inputEl.offsetWidth;
  inputEl.classList.add("is-invalid");
  inputEl.addEventListener(
    "animationend",
    () => inputEl.classList.remove("is-invalid"),
    { once: true }
  );
  inputEl.focus();
}

function showProfileModalError(errorId, message, inputEl) {
  const errEl = document.getElementById(errorId);
  if (errEl) {
    errEl.textContent = message;
    errEl.hidden = false;
  }
  shakeProfileInput(inputEl);
}

function clearProfileModalError(errorId) {
  const errEl = document.getElementById(errorId);
  if (errEl) {
    errEl.textContent = "";
    errEl.hidden = true;
  }
}

function renderProfileListRows() {
  const profileList = document.getElementById("profile-list");
  const emptyFilter = document.getElementById("profile-empty-filter");
  const filterInput = document.getElementById("profile-filter-input");
  if (!profileList) return;

  const query = (filterInput?.value || "").trim().toLowerCase();
  const ordered = [...loadedProfilesCache].sort((a, b) => {
    if (a === loadedCurrentProfile) return -1;
    if (b === loadedCurrentProfile) return 1;
    return a.localeCompare(b);
  });
  const visible = query
    ? ordered.filter((name) => name.toLowerCase().includes(query))
    : ordered;

  profileList.replaceChildren();
  if (emptyFilter) {
    emptyFilter.hidden = visible.length > 0 || ordered.length === 0;
  }

  const canDeleteOthers = loadedProfilesCache.length > 1;
  visible.forEach((profile) => {
    const isActive = profile === loadedCurrentProfile;
    const item = document.createElement("div");
    item.className = `profile-item${isActive ? " active" : ""}`;
    item.setAttribute("role", "listitem");
    if (isActive) {
      item.setAttribute("aria-current", "true");
    }

    const identity = document.createElement("div");
    identity.className = "profile-item-identity";

    const nameEl = document.createElement("span");
    nameEl.className = "profile-item-name";
    nameEl.textContent = profile;
    identity.appendChild(nameEl);

    if (isActive) {
      const badge = document.createElement("span");
      badge.className = "current-profile-badge";
      badge.textContent = "ACTIVE";
      identity.appendChild(badge);
    }

    const actions = document.createElement("div");
    actions.className = "profile-item-actions";

    if (!isActive) {
      const switchBtn = document.createElement("button");
      switchBtn.type = "button";
      switchBtn.className = "import-export-button profile-row-switch";
      switchBtn.textContent = "Switch";
      switchBtn.setAttribute("aria-label", `Switch to ${profile}`);
      switchBtn.addEventListener("click", () => switchToProfile(profile));
      actions.appendChild(switchBtn);
    }

    const dupBtn = document.createElement("button");
    dupBtn.type = "button";
    dupBtn.className = "profile-row-btn";
    dupBtn.textContent = "Duplicate";
    dupBtn.setAttribute("aria-label", `Duplicate ${profile}`);
    dupBtn.addEventListener("click", () => openDuplicateModal(profile));
    actions.appendChild(dupBtn);

    const exportBtn = document.createElement("button");
    exportBtn.type = "button";
    exportBtn.className = "profile-row-btn";
    exportBtn.textContent = "Export";
    exportBtn.setAttribute("aria-label", `Export ${profile}`);
    exportBtn.addEventListener("click", () => exportProfile(profile));
    actions.appendChild(exportBtn);

    if (!isActive && canDeleteOthers) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "profiles-delete-btn";
      delBtn.title = "Delete profile";
      delBtn.textContent = "×";
      delBtn.setAttribute("aria-label", `Delete ${profile}`);
      delBtn.addEventListener("click", () => openDeleteModal(profile));
      actions.appendChild(delBtn);
    } else if (canDeleteOthers) {
      const spacer = document.createElement("span");
      spacer.className = "profiles-icon-spacer";
      spacer.setAttribute("aria-hidden", "true");
      actions.appendChild(spacer);
    }

    item.append(identity, actions);
    profileList.appendChild(item);
  });
}

// The startup update can cover a profile control without taking keyboard focus.
function focusCoveringUpdate() {
  const update = document.getElementById("update-notification-modal");
  if (!update || update.inert) return false;
  if (update.contains(document.activeElement)) return true;
  update.querySelector("input, button")?.focus();
  return update.contains(document.activeElement);
}

function trapProfileModalFocus(modal) {
  if (!modal || modal.dataset.focusTrap === "true") return;
  modal.dataset.focusTrap = "true";
  // clicking the backdrop mustn't drop focus to the page behind
  modal.addEventListener("mousedown", (e) => {
    if (e.target === modal) e.preventDefault();
  });
}

// Listen on document so Tab and Escape still work if focus falls back to the body.
document.addEventListener("keydown", (e) => {
  if (e.defaultPrevented || !["Tab", "Escape", "Enter", " "].includes(e.key)) return;
  if (e.key !== "Tab" && (e.isComposing || e.keyCode === 229)) return;
  const modal = activeProfileModal;
  const scope = modal || document.getElementById("profiles");
  const fallback = e.target === document || e.target === document.body || e.target === document.documentElement;
  if (!fallback && !scope?.contains(e.target)) return;
  if (focusCoveringUpdate()) {
    e.preventDefault();
    e.stopPropagation();
    return;
  }
  if (!modal) return;
  if (e.key === "Escape") {
    e.preventDefault();
    if (modal.id === "duplicate-profile-modal") hideDuplicateModal();
    else if (modal.id === "import-profile-modal") hideImportModal();
    else if (modal.id === "delete-profile-modal") hideDeleteModal();
  } else if (e.key === "Tab") {
    e.preventDefault();
    const items = Array.from(modal.querySelectorAll("input, button"));
    const index = items.indexOf(document.activeElement);
    const next = e.shiftKey ? (index < 0 ? items.length : index) - 1 : index + 1;
    items[(next + items.length) % items.length]?.focus();
  }
}, true); // Intercept a covered input's Enter before its submit handler runs.

function handleProfileNameKeydown(e, submit) {
  if (e.key !== "Enter") return;
  // script.js would cancel Enter and blur the textbox even for IME keyCode 229.
  e.stopPropagation();
  if (e.isComposing || e.keyCode === 229) return;
  e.preventDefault();
  if (!e.repeat) submit();
}

function setupProfileControls() {
  // Native Shift+Tab from the update can land back on a covered row or dialog button.
  document.getElementById("profiles")?.addEventListener("focusin", focusCoveringUpdate);
  ["duplicate-profile-modal", "import-profile-modal", "delete-profile-modal"].forEach((id) =>
    trapProfileModalFocus(document.getElementById(id))
  );

  const newInput = document.getElementById("new-profile-name");
  const newHint = document.getElementById("new-profile-name-hint");
  if (newInput && newInput.dataset.bound !== "true") {
    newInput.dataset.bound = "true";
    newInput.addEventListener("input", () => {
      newInput.classList.remove("is-invalid");
      updateProfileNameHint(newInput, newHint);
    });
    newInput.addEventListener("keydown", (e) => handleProfileNameKeydown(e, createNewProfile));
  }

  const filterInput = document.getElementById("profile-filter-input");
  if (filterInput && filterInput.dataset.bound !== "true") {
    filterInput.dataset.bound = "true";
    filterInput.addEventListener("input", renderProfileListRows);
  }

  const dupInput = document.getElementById("duplicate-new-name");
  const dupHint = document.getElementById("duplicate-name-hint");
  if (dupInput && dupInput.dataset.bound !== "true") {
    dupInput.dataset.bound = "true";
    dupInput.addEventListener("input", () => {
      dupInput.classList.remove("is-invalid");
      clearProfileModalError("duplicate-modal-error");
      updateProfileNameHint(dupInput, dupHint);
    });
    dupInput.addEventListener("keydown", (e) => handleProfileNameKeydown(e, confirmDuplicateProfile));
  }

  const importInput = document.getElementById("modal-profile-name");
  const importHint = document.getElementById("import-name-hint");
  if (importInput && importInput.dataset.bound !== "true") {
    importInput.dataset.bound = "true";
    importInput.addEventListener("input", () => {
      importInput.classList.remove("is-invalid");
      clearProfileModalError("import-modal-error");
      updateProfileNameHint(importInput, importHint);
    });
    importInput.addEventListener("keydown", (e) => handleProfileNameKeydown(e, confirmImportProfile));
  }

  const dupModal = document.getElementById("duplicate-profile-modal");
  if (dupModal && dupModal.dataset.bound !== "true") {
    dupModal.dataset.bound = "true";
    dupModal.addEventListener("click", (e) => {
      if (e.target === dupModal) hideDuplicateModal();
    });
  }

  const importModal = document.getElementById("import-profile-modal");
  if (importModal && importModal.dataset.bound !== "true") {
    importModal.dataset.bound = "true";
    importModal.addEventListener("click", (e) => {
      if (e.target === importModal) hideImportModal();
    });
  }

  const deleteModal = document.getElementById("delete-profile-modal");
  if (deleteModal && deleteModal.dataset.bound !== "true") {
    deleteModal.dataset.bound = "true";
    deleteModal.addEventListener("click", (e) => {
      if (e.target === deleteModal) hideDeleteModal();
    });
  }
}

async function loadProfiles() {
  const settings = await loadAllSettings();
  loadInputs(settings);
  updateDiscordUniversalRouteText(); // loadInputs puts the saved command style back, which an old macOS ignores

  setupProfileControls();
  setupFileInputListener();
  await loadProfileList();
}

async function loadProfileList() {
  try {
    const profiles = await eel.listProfiles()();
    const currentProfile = await eel.getCurrentProfile()();
    loadedProfilesCache = Array.isArray(profiles) ? profiles : [];
    loadedCurrentProfile = currentProfile || "";

    const countEl = document.getElementById("profile-count");
    if (countEl) {
      const count = loadedProfilesCache.length;
      countEl.textContent = `${count} ${count === 1 ? "profile" : "profiles"}`;
    }

    const filterWrap = document.getElementById("profile-filter-wrap");
    const filterInput = document.getElementById("profile-filter-input");
    if (filterWrap) {
      const showFilter = loadedProfilesCache.length > 5;
      filterWrap.hidden = !showFilter;
      if (!showFilter && filterInput) filterInput.value = "";
    }

    renderProfileListRows();
  } catch (error) {
    console.error("Error loading profiles:", error);
    showProfileStatus("profile-status-banner", `Could not load profiles: ${error}`, "error");
  }
}

async function switchToProfile(profileName) {
  try {
    const [success, message] = await eel.switchProfile(profileName)();
    if (success) {
      showProfileStatus("profile-status-banner", message, "success");

      // Fully refresh GUI like a page reload
      await refreshAllSettings(profileName);

      await loadProfileList();
    } else {
      showProfileStatus("profile-status-banner", message, "error");
    }
  } catch (error) {
    showProfileStatus("profile-status-banner", `Error: ${error}`, "error");
  }
}

async function refreshAllSettings(profile) {
  try {
    if (typeof invalidateAITokenPopups === "function") await invalidateAITokenPopups(profile);
    // First, so alarm writes stay off from the start of the switch until the new profile's alarms load.
    if (typeof restoreAlarms === "function") {
      await restoreAlarms();
    }

    const settings = await loadAllSettings();

    // Update all input elements with new settings
    loadInputs(settings);
    updateDiscordUniversalRouteText();

    // Reload gather tab (field settings)
    const currentGatherTab = document.querySelector(".gather-tab-item.active");
    if (currentGatherTab && typeof switchGatherTab === "function") {
      await switchGatherTab(currentGatherTab);
    } else if (typeof switchGatherTab === "function") {
      // Default to field 1 if no active tab
      const field1Tab = document.getElementById("field-1");
      if (field1Tab) await switchGatherTab(field1Tab);
    }

    if (typeof loadCollect === "function") {
      await loadCollect();
    }

    if (typeof loadBoost === "function") {
      loadBoost();
    }

    if (typeof loadKill === "function") {
      loadKill();
    }

    if (typeof loadQuests === "function") {
      loadQuests();
    }

    if (typeof loadPlanters === "function") {
      await loadPlanters();
    }

    // Reload home tasks
    if (typeof loadTasks === "function") {
      await loadTasks();
    }

    if (typeof loadConfig === "function") {
      await loadConfig();
    }

    // SSA Roller settings are profile data outside loadInputs; refresh its form too.
    if (typeof restoreSsaRollerSettings === "function") {
      await restoreSsaRollerSettings();
    }
    if (typeof restoreMutationRollingSettings === "function") {
      await restoreMutationRollingSettings();
    }

    console.log("All settings refreshed for new profile");
  } catch (error) {
    console.error("Error refreshing settings:", error);
  }
}

function updateDiscordUniversalRouteText() {
  const modeElement = document.getElementById("discord_delivery_mode");
  const webhookInput = document.getElementById("webhook_link");
  const channelInput = document.getElementById("discord_channel_id");
  const botTokenInput = document.getElementById("discord_bot_token");
  if (!modeElement || !webhookInput || !channelInput) return;

  const mode = getDropdownValue(modeElement) || "both";
  const webhookForm = webhookInput.closest("form");
  const channelForm = channelInput.closest("form");
  const botTokenForm = botTokenInput?.closest("form");

  if (botTokenForm) botTokenForm.style.display = mode === "webhook" ? "none" : "flex";
  if (webhookForm) webhookForm.style.display = mode === "discord_bot" ? "none" : "flex";
  if (channelForm) channelForm.style.display = mode === "discord_bot" ? "flex" : "none";
  updateDiscordCommandStyleText();
}

// Shows which activation command the bot answers to. Old macOS (discord.py 1.x) only supports fuzz!, so the choice is locked there.
async function updateDiscordCommandStyleText() {
  const styleElement = document.getElementById("discord_command_style");
  const modeElement = document.getElementById("discord_delivery_mode");
  const form = styleElement?.closest("form");
  if (!styleElement || !form) return;

  let legacy = false;
  try {
    legacy = await eel.usesLegacyDiscordBot()();
  } catch (error) {
    console.error("Could not check the Discord bot version:", error);
  }
  if (legacy) setDropdownValue(styleElement, "prefix");
  const prefix = legacy || getDropdownValue(styleElement) === "prefix";

  const mode = modeElement ? getDropdownValue(modeElement) || "both" : "both";
  form.style.display = mode === "webhook" ? "none" : "flex";
  styleElement.style.pointerEvents = legacy ? "none" : "";
  styleElement.style.opacity = legacy ? "0.6" : "";

  const desc = form.querySelector("p");
  if (!desc) return;
  const example = prefix ? "<code>fuzz!status</code>" : "<code>/status</code>";
  let html = `Bot commands are currently typed as <strong>${prefix ? "fuzz!" : "/"}</strong>, for example ${example}.`;
  if (legacy) {
    html += " This macOS version only supports <code>fuzz!</code> commands.";
  }
  if (prefix) {
    html += " Enable Message Content access in the Discord Developer Portal so the bot can read them. If it is unavailable, mention the bot instead, for example <code>@Bot status</code>.";
  }
  desc.innerHTML = html;
}

async function createNewProfile() {
  if (activeProfileModal || profileModalSubmitting || focusCoveringUpdate()) return;
  const nameInput = document.getElementById("new-profile-name");
  const hintEl = document.getElementById("new-profile-name-hint");
  const name = (nameInput?.value || "").trim();

  if (!name) {
    shakeProfileInput(nameInput);
    showProfileStatus("profile-status-banner", "Enter a profile name first.", "error");
    return;
  }

  profileModalSubmitting = true;
  try {
    const [success, message] = await eel.createProfile(name)();
    if (success) {
      showProfileStatus("profile-status-banner", message, "success");
      nameInput.value = "";
      if (hintEl) hintEl.textContent = "";
      await loadProfileList();
    } else {
      shakeProfileInput(nameInput);
      showProfileStatus("profile-status-banner", message, "error");
    }
  } catch (error) {
    showProfileStatus("profile-status-banner", `Error: ${error}`, "error");
  } finally {
    profileModalSubmitting = false;
  }
}

function openDeleteModal(profileName) {
  if (activeProfileModal || profileModalSubmitting || focusCoveringUpdate()) return;
  pendingDeleteProfile = profileName;
  profileLastFocus = document.activeElement;
  const modal = document.getElementById("delete-profile-modal");
  const target = document.getElementById("delete-modal-target");
  const cancelBtn = document.getElementById("delete-modal-cancel");
  if (!modal || !target) return;

  target.textContent = profileName;
  modal.style.display = "flex";
  setProfileModalInert(modal);
  requestAnimationFrame(() => cancelBtn?.focus());
}

function hideDeleteModal(restoreFocus = true) {
  // stay open until the reply arrives, so its result shows in this dialog
  if (profileModalSubmitting && restoreFocus) return;
  const modal = document.getElementById("delete-profile-modal");
  if (modal) modal.style.display = "none";
  clearProfileModalInert(modal);
  pendingDeleteProfile = "";
  if (restoreFocus && profileLastFocus?.isConnected) {
    profileLastFocus.focus?.();
  }
  profileLastFocus = null;
}

async function confirmDeleteProfile() {
  const profileName = pendingDeleteProfile;
  if (!profileName || profileModalSubmitting) return;
  profileModalSubmitting = true;

  try {
    const [success, message] = await eel.deleteProfile(profileName)();
    hideDeleteModal(false);
    if (success) {
      showProfileStatus("profile-status-banner", message, "success");
      await loadProfileList();
    } else {
      showProfileStatus("profile-status-banner", message, "error");
    }
    document.getElementById("new-profile-name")?.focus?.();
  } catch (error) {
    hideDeleteModal(false);
    showProfileStatus("profile-status-banner", `Error: ${error}`, "error");
    document.getElementById("new-profile-name")?.focus?.();
  } finally {
    profileModalSubmitting = false;
  }
}

function openDuplicateModal(sourceName) {
  if (activeProfileModal || profileModalSubmitting || focusCoveringUpdate()) return;
  pendingDuplicateSource = sourceName;
  profileLastFocus = document.activeElement;
  const modal = document.getElementById("duplicate-profile-modal");
  const sourceEl = document.getElementById("duplicate-modal-source");
  const input = document.getElementById("duplicate-new-name");
  const hint = document.getElementById("duplicate-name-hint");
  if (!modal || !sourceEl || !input) return;

  sourceEl.textContent = sourceName;
  input.value = `${sourceName}_copy`;
  input.classList.remove("is-invalid");
  clearProfileModalError("duplicate-modal-error");
  updateProfileNameHint(input, hint);
  modal.style.display = "flex";
  setProfileModalInert(modal);
  requestAnimationFrame(() => {
    input.focus();
    input.select();
  });
}

function hideDuplicateModal(restoreFocus = true) {
  if (profileModalSubmitting && restoreFocus) return;
  const modal = document.getElementById("duplicate-profile-modal");
  const input = document.getElementById("duplicate-new-name");
  const hint = document.getElementById("duplicate-name-hint");
  if (modal) modal.style.display = "none";
  clearProfileModalInert(modal);
  if (input) {
    input.value = "";
    input.classList.remove("is-invalid");
  }
  if (hint) hint.textContent = "";
  clearProfileModalError("duplicate-modal-error");
  pendingDuplicateSource = "";
  if (restoreFocus && profileLastFocus?.isConnected) {
    profileLastFocus.focus?.();
  }
  profileLastFocus = null;
}

async function confirmDuplicateProfile() {
  const sourceName = pendingDuplicateSource;
  const newNameInput = document.getElementById("duplicate-new-name");
  const newName = (newNameInput?.value || "").trim();

  if (!sourceName || profileModalSubmitting) return;
  if (!newName) {
    showProfileModalError("duplicate-modal-error", "Enter a name for the duplicated profile.", newNameInput);
    return;
  }

  profileModalSubmitting = true;
  try {
    const [success, message] = await eel.duplicateProfile(sourceName, newName)();
    if (success) {
      hideDuplicateModal(false);
      showProfileStatus("profile-status-banner", message, "success");
      await loadProfileList();
      document.getElementById("new-profile-name")?.focus?.();
    } else {
      showProfileModalError("duplicate-modal-error", message, newNameInput);
    }
  } catch (error) {
    showProfileModalError("duplicate-modal-error", `Error: ${error}`, newNameInput);
  } finally {
    profileModalSubmitting = false;
  }
}

async function exportProfile(profileName) {
  if (!profileName) {
    showProfileStatus("profile-status-banner", "Choose a profile to export.", "error");
    return;
  }

  try {
    const result = await eel.exportProfile(profileName)();
    const [success, contentOrMessage, filename] = result;

    if (success) {
      const blob = new Blob([contentOrMessage], { type: "application/json" });
      const url = URL.createObjectURL(blob);

      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);

      URL.revokeObjectURL(url);

      showProfileStatus("profile-status-banner", `Exported ${filename}`, "success");
    } else {
      showProfileStatus("profile-status-banner", contentOrMessage, "error");
    }
  } catch (error) {
    showProfileStatus("profile-status-banner", `Error: ${error}`, "error");
  }
}

function showImportModal(fileName) {
  if (activeProfileModal || profileModalSubmitting || focusCoveringUpdate()) {
    const fileInput = document.getElementById("import-profile-file");
    if (fileInput) {
      fileInput.value = "";
      delete fileInput.dataset.selectedFile;
    }
    return;
  }
  profileLastFocus = document.activeElement;
  const modal = document.getElementById("import-profile-modal");
  const selectedFileSpan = document.getElementById("modal-selected-file");
  const profileNameInput = document.getElementById("modal-profile-name");
  const hint = document.getElementById("import-name-hint");

  if (!modal || !selectedFileSpan || !profileNameInput) return;

  const baseName = fileName.replace(/\.(json|ini)$/i, "").replace(/[^\w-]+/g, "_").replace(/^_+|_+$/g, "").toLowerCase();
  selectedFileSpan.textContent = fileName;
  profileNameInput.value = baseName || "imported_profile";
  profileNameInput.classList.remove("is-invalid");
  clearProfileModalError("import-modal-error");
  updateProfileNameHint(profileNameInput, hint);
  modal.style.display = "flex";
  setProfileModalInert(modal);

  requestAnimationFrame(() => {
    profileNameInput.focus();
    profileNameInput.select();
  });
}

function hideImportModal(restoreFocus = true) {
  if (profileModalSubmitting && restoreFocus) return;
  const modal = document.getElementById("import-profile-modal");
  const profileNameInput = document.getElementById("modal-profile-name");
  const fileInput = document.getElementById("import-profile-file");
  const hint = document.getElementById("import-name-hint");

  if (modal) modal.style.display = "none";
  clearProfileModalInert(modal);
  if (profileNameInput) {
    profileNameInput.classList.remove("is-invalid");
  }
  if (hint) hint.textContent = "";
  clearProfileModalError("import-modal-error");

  if (fileInput) {
    fileInput.value = "";
    delete fileInput.dataset.selectedFile;
  }

  if (restoreFocus && profileLastFocus?.isConnected) {
    profileLastFocus.focus?.();
  }
  profileLastFocus = null;
}

async function confirmImportProfile() {
  const fileInput = document.getElementById("import-profile-file");
  const profileNameInput = document.getElementById("modal-profile-name");

  if (profileModalSubmitting) return;
  if (!fileInput?.files || fileInput.files.length === 0) {
    hideImportModal();
    showProfileStatus("profile-status-banner", "No file selected for import.", "error");
    return;
  }

  const profileName = (profileNameInput?.value || "").trim();
  if (!profileName) {
    showProfileModalError("import-modal-error", "Enter a profile name.", profileNameInput);
    return;
  }

  const file = fileInput.files[0];
  profileModalSubmitting = true;

  try {
    // Windows can save .ini files as UTF-16, which file.text() can't read
    const bytes = new Uint8Array(await file.arrayBuffer());
    const encoding = bytes[0] === 0xff && bytes[1] === 0xfe ? "utf-16le" : "utf-8";
    const fileContent = new TextDecoder(encoding).decode(bytes);
    const fromNatro = file.name.toLowerCase().endsWith(".ini");
    const importer = fromNatro ? eel.importNatroConfig : eel.importProfileContent;
    const [success, message] = await importer(fileContent, profileName)();

    if (success) {
      hideImportModal(false);
      // a Natro import lists what the player still has to set up, so it stays until the next message
      showProfileStatus("profile-status-banner", message, "success", fromNatro);
      await loadProfileList();
      document.getElementById("new-profile-name")?.focus?.();
    } else {
      showProfileModalError("import-modal-error", message, profileNameInput);
    }
  } catch (error) {
    showProfileModalError("import-modal-error", `Error: ${error}`, profileNameInput);
  } finally {
    profileModalSubmitting = false;
  }
}

// loadProfiles() runs on every visit to the Profiles subtab, so bind only once.
function setupFileInputListener() {
  const importFileInput = document.getElementById("import-profile-file");
  if (importFileInput && importFileInput.dataset.changeBound !== "true") {
    importFileInput.dataset.changeBound = "true";
    importFileInput.addEventListener("change", function (e) {
      if (e.target.files && e.target.files.length > 0) {
        const fileName = e.target.files[0].name;
        e.target.dataset.selectedFile = fileName;
        showImportModal(fileName);
      } else {
        delete e.target.dataset.selectedFile;
      }
    });
  } else if (!importFileInput) {
    console.error("Could not find import-profile-file element");
  }
}

function showProfileStatus(elementId, message, type, stay = false) {
  const statusElement = document.getElementById(elementId) || document.getElementById("profile-status-banner");
  if (!statusElement) return;

  if (profileStatusTimer) {
    clearTimeout(profileStatusTimer);
    profileStatusTimer = null;
  }

  const status = document.createElement("div");
  status.className = `profile-status ${type}`;

  const text = document.createElement("span");
  text.textContent = message;
  status.appendChild(text);

  statusElement.replaceChildren(status);
  if (stay) return;
  profileStatusTimer = setTimeout(() => {
    statusElement.replaceChildren();
    profileStatusTimer = null;
  }, 5000);
}

// Trigger beta update from commit hash
async function triggerBetaUpdate() {
  const el = document.getElementById("beta_commit_hash");
  if (!el) return alert("Beta commit input not found.");
  const hash = el.value.trim();
  const isLatest = hash.toLowerCase() === "latest";
  if (!isLatest && !/^[0-9a-fA-F]{7}$/.test(hash)) {
    return alert('Please enter a valid 7-character hex commit hash, or "latest".');
  }

  const target = isLatest ? "the latest main" : `commit ${hash}`;
  if (!confirm(`Update macro from ${target}? This will backup and apply files.`)) return;

  try {
    if (window.updateProgress) window.updateProgress(0, `Starting update to ${hash}`);
    // The app closes on success, so returning at all means the update failed.
    await eel.updateFromHash(hash)();
    alert("Update failed or was aborted. Check logs for details.");
  } catch (e) {
    console.error(e);
    alert("Error initiating update: " + e);
  }
}

let diagnosticsRunning = false;
let diagnosticsTimer = null;

function showDiagnostics(state) {
  const button = document.getElementById("diagnostics_toggle");
  if (!button || !state) return;
  const status = document.getElementById("diagnostics_status");
  const finished = diagnosticsRunning && !state.running;
  diagnosticsRunning = state.running;
  button.textContent = state.running ? "Stop Recording" : "Start Recording";
  if (state.finishing) {
    status.textContent = "Finishing the recording.";
  } else if (state.running) {
    const seconds = String(state.remaining % 60).padStart(2, "0");
    status.textContent = `Recording, ${Math.floor(state.remaining / 60)}:${seconds} left.`;
  } else if (finished) {
    status.textContent = "Recording finished. The result is below.";
  }
  document.getElementById("diagnostics_result").style.display = state.report ? "block" : "none";
  const report = document.getElementById("diagnostics_report");
  if (report.value !== state.report) report.value = state.report;
  clearTimeout(diagnosticsTimer);
  if (state.running) diagnosticsTimer = setTimeout(refreshDiagnostics, 1000);
}

async function refreshDiagnostics() {
  showDiagnostics(await eel.getDiagnostics()());
}

async function toggleDiagnostics() {
  if (diagnosticsRunning) {
    showDiagnostics(await eel.stopDiagnostics()());
    return;
  }
  const minutes = Number(getDropdownValue(document.getElementById("diagnostics_minutes")));
  const state = await eel.startDiagnostics(minutes, document.getElementById("diagnostics_capture").checked)();
  showDiagnostics(state);
  if (!state.running) {
    document.getElementById("diagnostics_status").textContent = "Could not start recording. Check the terminal for the error.";
  }
}

async function copyDiagnostics() {
  const report = document.getElementById("diagnostics_report");
  try {
    await navigator.clipboard.writeText(report.value);
  } catch (e) {
    report.select();
    document.execCommand("copy");
  }
  const button = document.getElementById("diagnostics_copy");
  button.textContent = "Copied";
  setTimeout(() => (button.textContent = "Copy"), 1500);
}

function saveDiagnostics() {
  const text = document.getElementById("diagnostics_report").value;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  a.download = `fuzzy_diagnostics_${Math.floor(Date.now() / 1000)}.txt`;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

async function clearDiagnostics() {
  if (!confirm("Delete the saved diagnostics result?")) return;
  const state = await eel.clearDiagnostics()();
  showDiagnostics(state);
  document.getElementById("diagnostics_status").textContent = state.report ? "Could not clear the saved result." : "Result cleared.";
}

function openLogFolder() {
  eel.openLogFolder()();
}

// Export debug folder (profile, logs, system info)
async function exportDebugFolder() {
  try {
    const current = await eel.getCurrentProfile()();
    const res = await eel.exportDebugZip(current)();
    if (!res) return alert("Failed to export debug folder.");
    if (res[0] !== true) return alert("Export failed: " + res[1]);

    const b64 = res[1];
    const filename = res[2] || `fuzzy_debug.zip`;

    const byteCharacters = atob(b64);
    const byteNumbers = new Array(byteCharacters.length);
    for (let i = 0; i < byteCharacters.length; i++) {
      byteNumbers[i] = byteCharacters.charCodeAt(i);
    }
    const byteArray = new Uint8Array(byteNumbers);
    const blob = new Blob([byteArray], { type: "application/zip" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } catch (e) {
    console.error(e);
    alert("Failed to export debug folder: " + e);
  }
}
