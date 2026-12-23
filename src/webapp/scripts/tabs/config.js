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

async function loadProfiles() {
  const settings = await loadAllSettings();
  loadInputs(settings);
  updateDiscordUniversalRouteText(); // loadInputs puts the saved command style back, which an old macOS ignores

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
    const fileContent = await file.text();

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
  showDiagnostics(await eel.clearDiagnostics()());
  document.getElementById("diagnostics_status").textContent = "Result cleared.";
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
