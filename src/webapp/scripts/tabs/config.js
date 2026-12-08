/*
=============================================
Config Tab
=============================================
*/

async function switchConfigTab(target) {
  setActiveSubtab("activeConfigSubtab", target.id);
  //remove the active classes and hide all tabs
  Array.from(document.getElementsByClassName("config-tab-item")).forEach(
    (x) => {
      x.classList.remove("active");
      document.getElementById(x.id.split("-")[1]).style.display = "none";
    }
  );
  //add active class
  target.classList.add("active");
  //get the element of the page to show
  const showElement = document.getElementById(target.id.split("-")[1]);
  showElement.style.display = "block";
  //scroll back to top
  showElement.scrollTo(0, 0);
  // If switching to profiles subtab, load profiles content
  if (target.id === "setting-profiles" && typeof loadProfiles === "function") {
    await loadProfiles();
  }
}

async function loadConfig() {
  const settings = await loadAllSettings();
  setDropdownData("hidden_patterns", await eel.getPatterns()());
  loadInputs(settings);
  updateDiscordUniversalRouteText();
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

  // Initialize search functionality
  initializePrioritySearch();

  // Initialize quick action buttons
  initializeQuickActions();
}

async function saveHiddenPatterns(ele) {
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
      desc: "The hotbar slot of your Glitter, used by field booster extending. Set to 0 to find Glitter in the inventory. Auto Field Boost and TAD alts have their own Glitter slots.",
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
  "token_detection_small.mlmodelc": { group: "Small", label: "Token Detection" },
  "loot_detection_small.mlmodelc": { group: "Small", label: "Loot Detection" },
  "token_detection_mini.mlmodelc": { group: "Mini", label: "Token Detection" },
  "loot_detection_mini.mlmodelc": { group: "Mini", label: "Loot Detection" },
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

  // Save to settings
  const data = { task_priority_order: order };
  eel.saveDictProfileSettings(data);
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
  });
}

let priorityQuickActionsInitialized = false;

function initializeQuickActions() {
  if (priorityQuickActionsInitialized) return;
  priorityQuickActionsInitialized = true;

  // Handle move to top buttons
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

    // Handle move to bottom buttons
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

/*
=============================================
Task rules: phases, groups and per-task run rules for the task queue.
Saved as the profile's task_schedule; the macro reads it in modules/task_schedule.py.
=============================================
*/

const TASK_PHASE_LABELS = { priority: "Priority", auto: "Auto", before_gather: "Pre-Gather" };
// Placed by the macro itself, so they take no rules.
const TASK_RULE_FIXED = ["planters", "stinger_hunt", "mondo_buff", "auto_field_boost"];
// Collects without a saved cooldown, so a failure or an offset can't be measured.
const TASK_RULE_UNTIMED_COLLECTS = ["collect_sprouts", "collect_sticker_sprout", "collect_sticker_stack"];

const TASK_RULE_FIELDS = [
  { section: "Execution", key: "cooldown", label: "Extra cooldown", unit: "s", kind: "int",
    hint: "Wait this long after the task runs before it can run again. 0 adds no wait." },
  { section: "Execution", key: "immediate", label: "Immediate priority", kind: "int",
    hint: "Above 0 runs ahead of every phase, highest first, and is checked again after each task." },
  { section: "Execution", key: "max_retries", label: "Max retries", kind: "int", timed: true,
    hint: "Failed collects in a row before it waits for its full cooldown. 0 uses Max task retries." },
  { section: "Execution", key: "failure_backoff", label: "Failure backoff", unit: "s", kind: "int", timed: true,
    hint: "Extra wait added for each failed collect in a row." },
  { section: "Scheduling", key: "window_start", label: "Window start", kind: "time",
    hint: "Earliest local time it may run. Empty allows any time." },
  { section: "Scheduling", key: "window_end", label: "Window end", kind: "time",
    hint: "Latest local time it may run. A start later than the end spans midnight." },
  { section: "Scheduling", key: "max_per_hour", label: "Max per hour", kind: "int",
    hint: "0 for no limit." },
  { section: "Scheduling", key: "max_per_session", label: "Max per session", kind: "int",
    hint: "0 for no limit. Resets when the macro restarts." },
  { section: "Scheduling", key: "collection_offset", label: "Collection offset", unit: "min", kind: "signed", timed: true,
    hint: "Shifts the ready time. -5 goes 5 minutes early; arriving early reads the real cooldown from the game." },
  { section: "Conditions", key: "require_converting", label: "Only when converting", kind: "bool",
    hint: "Runs only right after the macro converts, and never cuts a gather short." },
  { section: "Conditions", key: "min_bag_percent", label: "Min backpack %", kind: "float", min: 0, max: 100,
    hint: "Runs only when the backpack is at least this full. 0 ignores it." },
];

let taskSchedule = { tasks: {}, groups: {}, max_retries: 0 };
let taskRulesEditing = null; // { type: "task" | "group", id }

function setTaskSchedule(schedule) {
  const source = schedule && typeof schedule === "object" ? schedule : {};
  taskSchedule = {
    tasks: source.tasks && typeof source.tasks === "object" ? { ...source.tasks } : {},
    groups: source.groups && typeof source.groups === "object" ? { ...source.groups } : {},
    max_retries: Number(source.max_retries) || 0,
  };
  const input = document.getElementById("task-schedule-max-retries");
  if (input) input.value = taskSchedule.max_retries;
}

function taskRulesApply(taskId) {
  return !taskId.startsWith("quest_") && !TASK_RULE_FIXED.includes(taskId);
}

function taskHasPhase(taskId) {
  return taskRulesApply(taskId) && !taskId.startsWith("gather_") && !taskId.startsWith("badge_");
}

function taskIsTimedCollect(taskId) {
  return taskId.startsWith("collect_") && !TASK_RULE_UNTIMED_COLLECTS.includes(taskId);
}

function taskGroupKey(taskId) {
  const key = (taskSchedule.tasks[taskId] || {}).group || "";
  return key && taskSchedule.groups[key] ? key : "";
}

function taskRuleSummary(taskId) {
  const entry = taskSchedule.tasks[taskId] || {};
  const group = taskGroupKey(taskId);
  const parts = [];
  const phase = group ? taskSchedule.groups[group].phase : entry.phase;
  if (taskHasPhase(taskId) && phase && phase !== "auto") parts.push(TASK_PHASE_LABELS[phase] || phase);
  if (group) parts.push(taskSchedule.groups[group].label || group);
  if (Number(entry.immediate) > 0) parts.push(`Immediate ${entry.immediate}`);
  const ruled = TASK_RULE_FIELDS.some((field) => field.key !== "immediate" && entry[field.key]);
  if (ruled && !parts.length) parts.push("Rules");
  return parts.join(" · ");
}

function refreshTaskRuleChips() {
  document.querySelectorAll("#task_priority_order-container .drag-item[data-id]").forEach((item) => {
    const chip = item.querySelector(".task-rule-chip");
    if (!chip) return;
    const summary = taskRuleSummary(item.dataset.id);
    chip.textContent = summary;
    chip.hidden = !summary;
  });
}

function saveTaskSchedule() {
  eel.saveProfileSetting("task_schedule", taskSchedule);
  refreshTaskRuleChips();
}

function taskRuleInput(field, value) {
  const id = `task-rule-${field.key}`;
  if (field.kind === "bool") {
    return `<label class="task-rule-row task-rule-check" for="${id}">
        <span class="task-rule-label">${field.label}<small>${field.hint}</small></span>
        <input type="checkbox" id="${id}" data-rule="${field.key}"${value ? " checked" : ""}>
      </label>`;
  }
  const type = field.kind === "time" ? "time" : "number";
  const attrs = field.kind === "time" ? "" :
    ` inputmode="${field.kind === "float" ? "decimal" : "numeric"}" step="${field.kind === "float" ? "any" : "1"}"` +
    (field.kind === "signed" ? "" : ` min="${field.min ?? 0}"`) + (field.max !== undefined ? ` max="${field.max}"` : "");
  const shown = value || "";
  return `<label class="task-rule-row" for="${id}">
      <span class="task-rule-label">${field.label}${field.unit ? ` (${field.unit})` : ""}<small>${field.hint}</small></span>
      <input type="${type}" id="${id}" data-rule="${field.key}" value="${escapeHtml(String(shown))}" placeholder="${field.kind === "time" ? "" : "0"}" autocomplete="off"${attrs}>
    </label>`;
}

function renderTaskRules() {
  const { type, id } = taskRulesEditing;
  const isGroup = type === "group";
  const entry = isGroup ? (taskSchedule.groups[id] || {}).defaults || {} : taskSchedule.tasks[id] || {};
  const group = isGroup ? id : taskGroupKey(id);
  const container = document.getElementById("task-rules-fields");
  const title = document.getElementById("task-rules-title");
  const note = document.getElementById("task-rules-note");
  let html = "";

  if (isGroup) {
    const info = taskSchedule.groups[id] || {};
    title.textContent = `Group: ${info.label || id}`;
    note.textContent = "Every task in the group runs in the group's phase. A rule left at 0 or empty on a task uses the group's value. Only one Pre-Gather task from a group runs per cycle.";
    html += `<label class="task-rule-row" for="task-rule-group-label"><span class="task-rule-label">Name</span>
      <input type="text" id="task-rule-group-label" maxlength="40" value="${escapeHtml(info.label || "")}" autocomplete="off"></label>`;
  } else {
    const item = document.querySelector(`#task_priority_order-container .drag-item[data-id="${CSS.escape(id)}"] .drag-text`);
    title.textContent = item ? item.textContent : id;
    note.textContent = group
      ? "Rules left at 0 or empty use the group's values."
      : "Rules left at 0 or empty don't limit the task.";
    const options = Object.entries(taskSchedule.groups)
      .map(([key, info]) => `<option value="${escapeHtml(key)}"${key === group ? " selected" : ""}>${escapeHtml(info.label || key)}</option>`)
      .join("");
    html += `<label class="task-rule-row" for="task-rule-group"><span class="task-rule-label">Group<small>Tasks in a group share its phase and default rules.</small></span>
      <select id="task-rule-group"><option value="">None</option>${options}<option value="__new__">New group…</option></select></label>
      <label class="task-rule-row" for="task-rule-new-group" id="task-rule-new-group-row" hidden><span class="task-rule-label">New group name</span>
      <input type="text" id="task-rule-new-group" maxlength="40" autocomplete="off"></label>`;
  }

  if (isGroup || taskHasPhase(id)) {
    const phase = isGroup ? (taskSchedule.groups[id] || {}).phase : group ? taskSchedule.groups[group].phase : entry.phase;
    const disabled = !isGroup && !!group;
    html += `<label class="task-rule-row" for="task-rule-phase"><span class="task-rule-label">Phase<small>${
      disabled ? "Set by the group." : "Priority runs first, Auto keeps its place in the list, Pre-Gather runs right before the next gather."
    }</small></span><select id="task-rule-phase"${disabled ? " disabled" : ""}>${Object.entries(TASK_PHASE_LABELS)
      .map(([value, label]) => `<option value="${value}"${(phase || "auto") === value ? " selected" : ""}>${label}</option>`)
      .join("")}</select></label>`;
  }

  let section = "";
  TASK_RULE_FIELDS.forEach((field) => {
    if (!isGroup && field.timed && !taskIsTimedCollect(id)) return;
    if (field.section !== section) {
      section = field.section;
      html += `<h4 class="task-rule-section">${section}</h4>`;
    }
    html += taskRuleInput(field, entry[field.key]);
  });
  container.innerHTML = html;

  document.getElementById("task-rules-delete-group").hidden = !isGroup;
  document.getElementById("task-rules-edit-group").hidden = isGroup || !group;
  const groupSelect = document.getElementById("task-rule-group");
  if (groupSelect) {
    groupSelect.addEventListener("change", () => {
      document.getElementById("task-rule-new-group-row").hidden = groupSelect.value !== "__new__";
      const phaseSelect = document.getElementById("task-rule-phase");
      if (phaseSelect) phaseSelect.disabled = groupSelect.value !== "" && groupSelect.value !== "__new__";
    });
  }
}

function openTaskRules(type, id) {
  taskRulesEditing = { type, id };
  renderTaskRules();
  const modal = document.getElementById("task-rules-modal");
  modal.style.display = "flex";
  const first = modal.querySelector("input, select");
  if (first) first.focus();
}

function closeTaskRules() {
  document.getElementById("task-rules-modal").style.display = "none";
  taskRulesEditing = null;
}

function readTaskRuleValues() {
  const values = {};
  document.querySelectorAll("#task-rules-fields [data-rule]").forEach((input) => {
    const field = TASK_RULE_FIELDS.find((item) => item.key === input.dataset.rule);
    let value;
    if (field.kind === "bool") value = input.checked;
    else if (field.kind === "time") value = input.value.trim();
    else {
      value = Number(input.value) || 0;
      if (field.kind !== "signed") value = Math.max(field.min ?? 0, value);
      if (field.max !== undefined) value = Math.min(field.max, value);
      if (field.kind !== "float") value = Math.trunc(value);
    }
    if (value) values[field.key] = value;
  });
  return values;
}

function saveTaskRules() {
  if (!taskRulesEditing) return;
  const { type, id } = taskRulesEditing;
  const rules = readTaskRuleValues();
  const phaseSelect = document.getElementById("task-rule-phase");
  if (type === "group") {
    const label = document.getElementById("task-rule-group-label").value.trim();
    taskSchedule.groups[id] = { label: label || taskSchedule.groups[id].label || id, phase: phaseSelect.value, defaults: rules };
  } else {
    const entry = { ...rules };
    let group = document.getElementById("task-rule-group").value;
    if (group === "__new__") {
      const label = document.getElementById("task-rule-new-group").value.trim();
      if (!label) {
        document.getElementById("task-rule-new-group").focus();
        return;
      }
      let index = 1;
      while (taskSchedule.groups[`group-${index}`]) index += 1;
      group = `group-${index}`;
      taskSchedule.groups[group] = { label, phase: phaseSelect && !phaseSelect.disabled ? phaseSelect.value : "auto", defaults: {} };
    }
    if (group) entry.group = group;
    else if (phaseSelect && phaseSelect.value !== "auto") entry.phase = phaseSelect.value;
    if (Object.keys(entry).length) taskSchedule.tasks[id] = entry;
    else delete taskSchedule.tasks[id];
  }
  saveTaskSchedule();
  closeTaskRules();
}

function deleteTaskGroup() {
  if (!taskRulesEditing || taskRulesEditing.type !== "group") return;
  const key = taskRulesEditing.id;
  delete taskSchedule.groups[key];
  Object.entries(taskSchedule.tasks).forEach(([taskId, entry]) => {
    if (entry.group !== key) return;
    const { group, ...rest } = entry;
    if (Object.keys(rest).length) taskSchedule.tasks[taskId] = rest;
    else delete taskSchedule.tasks[taskId];
  });
  saveTaskSchedule();
  closeTaskRules();
}

$("#config-placeholder")
  .load("../htmlImports/tabs/config.html", loadConfig) //load config tab
  .on("click", ".config-tab-item", (event) =>
    switchConfigTab(event.currentTarget)
  ) //navigate between fields
  .on("click", "#reset-task-priorities-button", (event) => {
    event.preventDefault();
    resetTaskPriorities();
  })
  .on("click", ".task-rules-btn", (event) => {
    const item = event.currentTarget.closest(".drag-item");
    if (item) openTaskRules("task", item.dataset.id);
  })
  .on("click", "#task-rules-edit-group", () => {
    const group = taskGroupKey(taskRulesEditing.id);
    if (group) openTaskRules("group", group);
  })
  .on("click", "#task-rules-delete-group", deleteTaskGroup)
  .on("click", "#task-rules-cancel", closeTaskRules)
  .on("click", "#task-rules-save", saveTaskRules)
  .on("click", "#task-rules-modal", (event) => {
    if (event.target.id === "task-rules-modal") closeTaskRules();
  })
  .on("keydown", "#task-rules-modal", (event) => {
    if (event.key === "Escape") closeTaskRules();
  })
  .on("change", "#task-schedule-max-retries", (event) => {
    taskSchedule.max_retries = Math.max(0, Math.min(10, Math.trunc(Number(event.currentTarget.value) || 0)));
    event.currentTarget.value = taskSchedule.max_retries;
    saveTaskSchedule();
  });

/*
=============================================
Profiles subtab logic (migrated from tabs/profiles.js)
=============================================
*/

async function loadProfiles() {
  const settings = await loadAllSettings();
  loadInputs(settings);

  // Load profile list
  await loadProfileList();

  // Set up file input event listener after HTML is loaded
  setupFileInputListener();
}

async function loadProfileList() {
  try {
    const profiles = await eel.listProfiles()();
    const currentProfile = await eel.getCurrentProfile()();

    // Update current profile display
    const currentProfileDisplay = document.getElementById(
      "current-profile-display"
    );
    if (currentProfileDisplay) {
      currentProfileDisplay.textContent = currentProfile;
    }

    // Update profile list
    const profileList = document.getElementById("profile-list");
    if (profileList) {
      profileList.innerHTML = "";
      profiles.forEach((profile) => {
        const isActive = profile === currentProfile;
        const profileItem = document.createElement("div");
        profileItem.className = `profile-item ${isActive ? "active" : ""}`;
        profileItem.innerHTML = `
          <div style="display: flex; align-items: center;">
            <span class="profile-item-name"></span>
            ${
              isActive
                ? '<span class="current-profile-badge">ACTIVE</span>'
                : ""
            }
          </div>
          <div class="profile-item-actions">
            ${
              !isActive
                ? '<button class="profile-btn profile-btn-primary">Switch</button>'
                : ""
            }
            ${
              !isActive && profiles.length > 1
                ? '<button class="profile-btn profile-btn-danger">Delete</button>'
                : ""
            }
          </div>
        `;
        profileItem.querySelector(".profile-item-name").textContent = profile;
        profileItem
          .querySelector(".profile-btn-primary")
          ?.addEventListener("click", () => switchToProfile(profile));
        profileItem
          .querySelector(".profile-btn-danger")
          ?.addEventListener("click", () => deleteProfileConfirm(profile));
        profileList.appendChild(profileItem);
      });
    }

    // Update duplicate source dropdown
    const duplicateSelect = document.getElementById("duplicate-source-profile");
    if (duplicateSelect) {
      duplicateSelect.innerHTML = "";
      profiles.forEach((profile) => {
        const option = document.createElement("option");
        option.value = profile;
        option.textContent = profile;
        if (profile === currentProfile) {
          option.selected = true;
        }
        duplicateSelect.appendChild(option);
      });
    }

    // Update export profile dropdown
    const exportSelect = document.getElementById("export-profile-select");
    if (exportSelect) {
      exportSelect.innerHTML = "";
      profiles.forEach((profile) => {
        const option = document.createElement("option");
        option.value = profile;
        option.textContent = profile;
        if (profile === currentProfile) {
          option.selected = true;
        }
        exportSelect.appendChild(option);
      });
    }
  } catch (error) {
    console.error("Error loading profiles:", error);
  }
}

async function switchToProfile(profileName) {
  try {
    const [success, message] = await eel.switchProfile(profileName)();
    if (success) {
      showProfileStatus("create-profile-status", message, "success");

      // Fully refresh GUI like a page reload
      await refreshAllSettings();

      // Reload profile list
      await loadProfileList();
    } else {
      showProfileStatus("create-profile-status", message, "error");
    }
  } catch (error) {
    showProfileStatus("create-profile-status", `Error: ${error}`, "error");
  }
}

async function refreshAllSettings() {
  try {
    // Load all settings from the new profile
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

    // Reload collect tab
    if (typeof loadCollect === "function") {
      await loadCollect();
    }

    // Reload boost tab
    if (typeof loadBoost === "function") {
      loadBoost();
    }

    // Reload kill tab
    if (typeof loadKill === "function") {
      loadKill();
    }

    // Reload quests tab
    if (typeof loadQuests === "function") {
      loadQuests();
    }

    // Reload planters tab
    if (typeof loadPlanters === "function") {
      await loadPlanters();
    }

    // Reload home tasks
    if (typeof loadTasks === "function") {
      await loadTasks();
    }

    // Reload config tab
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
}

async function createNewProfile() {
  const nameInput = document.getElementById("new-profile-name");
  const name = nameInput.value.trim();

  if (!name) {
    showProfileStatus(
      "create-profile-status",
      "Please enter a profile name",
      "error"
    );
    return;
  }

  try {
    const [success, message] = await eel.createProfile(name)();
    if (success) {
      showProfileStatus("create-profile-status", message, "success");
      nameInput.value = "";
      await loadProfileList();
    } else {
      showProfileStatus("create-profile-status", message, "error");
    }
  } catch (error) {
    showProfileStatus("create-profile-status", `Error: ${error}`, "error");
  }
}

async function deleteProfileConfirm(profileName) {
  if (
    confirm(
      `Are you sure you want to delete the profile "${profileName}"? This action cannot be undone.`
    )
  ) {
    try {
      const [success, message] = await eel.deleteProfile(profileName)();
      if (success) {
        showProfileStatus("create-profile-status", message, "success");
        await loadProfileList();
      } else {
        showProfileStatus("create-profile-status", message, "error");
      }
    } catch (error) {
      showProfileStatus("create-profile-status", `Error: ${error}`, "error");
    }
  }
}

async function duplicateExistingProfile() {
  const sourceSelect = document.getElementById("duplicate-source-profile");
  const newNameInput = document.getElementById("duplicate-new-name");

  const sourceName = sourceSelect.value;
  const newName = newNameInput.value.trim();

  if (!newName) {
    showProfileStatus(
      "duplicate-profile-status",
      "Please enter a new profile name",
      "error"
    );
    return;
  }

  try {
    const [success, message] = await eel.duplicateProfile(
      sourceName,
      newName
    )();
    if (success) {
      showProfileStatus("duplicate-profile-status", message, "success");
      newNameInput.value = "";
      await loadProfileList();
    } else {
      showProfileStatus("duplicate-profile-status", message, "error");
    }
  } catch (error) {
    showProfileStatus("duplicate-profile-status", `Error: ${error}`, "error");
  }
}

async function exportProfile() {
  const profileSelect = document.getElementById("export-profile-select");
  const profileName = profileSelect.value;

  if (!profileName) {
    showProfileStatus(
      "export-profile-status",
      "Please select a profile to export",
      "error"
    );
    return;
  }

  try {
    const result = await eel.exportProfile(profileName)();
    const [success, contentOrMessage, filename] = result;

    if (success) {
      // Create download link for the JSON content
      const blob = new Blob([contentOrMessage], { type: "application/json" });
      const url = URL.createObjectURL(blob);

      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);

      URL.revokeObjectURL(url);

      showProfileStatus(
        "export-profile-status",
        `Profile exported as ${filename}`,
        "success"
      );
    } else {
      showProfileStatus("export-profile-status", contentOrMessage, "error");
    }
  } catch (error) {
    showProfileStatus("export-profile-status", `Error: ${error}`, "error");
  }
}

function showImportModal(fileName) {
  const modal = document.getElementById("import-profile-modal");
  const selectedFileSpan = document.getElementById("modal-selected-file");
  const profileNameInput = document.getElementById("modal-profile-name");

  if (modal && selectedFileSpan && profileNameInput) {
    selectedFileSpan.textContent = fileName;
    profileNameInput.value = "imported_profile";
    modal.style.display = "flex";

    // Focus and select the input after modal is shown
    setTimeout(() => {
      profileNameInput.focus();
      profileNameInput.select();

      // Re-opening the modal must not stack Enter handlers, or one Enter press
      // would import the same file twice.
      if (profileNameInput._keyHandler) {
        profileNameInput.removeEventListener(
          "keydown",
          profileNameInput._keyHandler
        );
      }

      // Add keyboard event listener for Enter/Escape
      const handleKeyPress = function (e) {
        if (e.key === "Enter") {
          confirmImportProfile();
        } else if (e.key === "Escape") {
          hideImportModal();
        }
      };

      profileNameInput.addEventListener("keydown", handleKeyPress);

      // Store the handler so we can remove it later
      profileNameInput._keyHandler = handleKeyPress;
    }, 100);
  }
}

function hideImportModal() {
  const modal = document.getElementById("import-profile-modal");
  const profileNameInput = document.getElementById("modal-profile-name");
  const fileInput = document.getElementById("import-profile-file");
  const fileNameDisplay = document.getElementById("import-file-name");

  if (modal) {
    modal.style.display = "none";
  }

  // Clean up keyboard event listener
  if (profileNameInput && profileNameInput._keyHandler) {
    profileNameInput.removeEventListener(
      "keydown",
      profileNameInput._keyHandler
    );
    delete profileNameInput._keyHandler;
  }

  // Reset file input and display
  if (fileInput) {
    fileInput.value = "";
    delete fileInput.dataset.selectedFile;
  }

  if (fileNameDisplay) {
    fileNameDisplay.textContent = "No file selected";
  }
}

async function confirmImportProfile() {
  const fileInput = document.getElementById("import-profile-file");
  const profileNameInput = document.getElementById("modal-profile-name");

  if (!fileInput.files || fileInput.files.length === 0) {
    showProfileStatus(
      "import-profile-status",
      "No file selected for import",
      "error"
    );
    hideImportModal();
    return;
  }

  const profileName = profileNameInput.value.trim();
  if (!profileName) {
    alert("Please enter a profile name");
    profileNameInput.focus();
    return;
  }

  const file = fileInput.files[0];

  try {
    // Read file content as text
    const fileContent = await file.text();

    // Import the profile
    const [success, message] = await eel.importProfileContent(
      fileContent,
      profileName
    )();

    if (success) {
      showProfileStatus("import-profile-status", message, "success");
      hideImportModal();
      await loadProfileList();
    } else {
      showProfileStatus("import-profile-status", message, "error");
      // Don't hide modal on error so user can try again
    }
  } catch (error) {
    showProfileStatus("import-profile-status", `Error: ${error}`, "error");
    // Don't hide modal on error
  }
}

// Set up file input event listener (called after HTML is loaded)
// loadProfiles() runs on every visit to the Profiles subtab, so bind only once.
function setupFileInputListener() {
  const importFileInput = document.getElementById("import-profile-file");
  if (importFileInput && importFileInput.dataset.changeBound !== "true") {
    importFileInput.dataset.changeBound = "true";
    importFileInput.addEventListener("change", function (e) {
      const fileNameDisplay = document.getElementById("import-file-name");
      console.log("File input changed, files:", e.target.files);

      if (e.target.files && e.target.files.length > 0) {
        const fileName = e.target.files[0].name;
        console.log("Selected file:", fileName);

        // Store the selected file temporarily
        e.target.dataset.selectedFile = fileName;

        // Show the import modal
        showImportModal(fileName);

        console.log("Modal shown for file:", fileName);
      } else {
        console.log("No files selected");
        if (fileNameDisplay) {
          fileNameDisplay.textContent = "No file selected";
        }
        delete e.target.dataset.selectedFile;
      }
    });
    console.log("File input listener set up successfully");
  } else if (!importFileInput) {
    console.error("Could not find import-profile-file element");
  }
}

function showProfileStatus(elementId, message, type) {
  const statusElement = document.getElementById(elementId);
  if (statusElement) {
    const status = document.createElement("div");
    status.className = `profile-status ${type}`;
    status.textContent = message;
    statusElement.replaceChildren(status);
    // Clear status after 5 seconds
    setTimeout(() => {
      statusElement.innerHTML = "";
    }, 5000);
  }
}

// Trigger beta update from commit hash
async function triggerBetaUpdate() {
  const el = document.getElementById("beta_commit_hash");
  if (!el) return alert("Beta commit input not found.");
  const hash = el.value.trim();
  const re = /^[0-9a-fA-F]{7}$/;
  if (!re.test(hash)) return alert("Please enter a valid 7-character hex commit hash.");

  if (!confirm(`Update macro from commit ${hash}? This will backup and apply files.`)) return;

  try {
    if (window.updateProgress) window.updateProgress(0, `Starting update to ${hash}`);
    // call backend updater
    // The app closes on success, so returning at all means the update failed.
    await eel.updateFromHash(hash)();
    alert("Update failed or was aborted. Check logs for details.");
  } catch (e) {
    console.error(e);
    alert("Error initiating update: " + e);
  }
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
