// Escape text before interpolating it into innerHTML.
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

// The update button is an icon, so its state is in its name.
function setUpdateButton(updating) {
  const updateBtn = document.getElementById("update-btn");
  if (!updateBtn) return;
  const name = updating ? "Updating" : "Check for Updates";
  updateBtn.classList.toggle("active", updating);
  updateBtn.disabled = updating;
  updateBtn.title = name;
  updateBtn.setAttribute("aria-label", name);
}

// Expose a function to reset the update button from Python
window.updateButtonReset = function () {
  setUpdateButton(false);
  const progress = document.getElementById("update-progress");
  if (progress) progress.classList.add("d-none");
};
eel.expose(window.updateButtonReset, 'updateButtonReset');

window.updateProgress = function (percent, message) {
  const progress = document.getElementById("update-progress");
  const bar = document.getElementById("update-progress-bar");
  const label = document.getElementById("update-progress-label");
  const percentLabel = document.getElementById("update-progress-percent");

  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  if (progress) progress.classList.remove("d-none");
  if (bar) bar.style.width = `${value}%`;
  if (label) label.textContent = message || "Updating";
  if (percentLabel) percentLabel.textContent = `${Math.round(value)}%`;
  setUpdateButton(true);
};
eel.expose(window.updateProgress, "updateProgress");

async function checkForUpdatesOnStartup() {
  try {
    const isDisabled = await eel.getAutoUpdateCheckDisabled()();
    if (isDisabled) {
      console.log("Auto-update check is disabled");
      return;
    }

    const updateInfo = await eel.checkForUpdates()();
    if (updateInfo && updateInfo.available) {
      showUpdateModal(updateInfo);
    }
  } catch (error) {
    console.error("Error checking for updates:", error);
  }
}

function showUpdateModal(updateInfo) {
  const existingModal = document.getElementById("update-notification-modal");
  if (existingModal) {
    existingModal.remove();
  }

  const modal = document.createElement("div");
  modal.id = "update-notification-modal";
  modal.className = "modal-overlay";
  modal.innerHTML = `
    <div class="modal-dialog" role="dialog" aria-labelledby="update-title">
      <h3 id="update-title">Fuzzy Macro update available</h3>
      <dl class="update-versions">
        <dt>Installed version</dt><dd>${escapeHtml(updateInfo.current_version)}</dd>
        <dt>Latest version</dt><dd>${escapeHtml(updateInfo.latest_version)}</dd>
      </dl>
      <label class="update-preference">
        <input type="checkbox" id="dont-show-update-again">
        Disable automatic update checks
      </label>
      <div class="modal-actions">
        <button class="bar-button" onclick="closeUpdateModal()">Close</button>
        <button class="purple-button" onclick="startUpdate()">Update now</button>
      </div>
    </div>
  `;

  document.body.appendChild(modal);
}

async function closeUpdateModal() {
  const modal = document.getElementById("update-notification-modal");
  if (!modal) return;

  const disableChecks = modal.querySelector("#dont-show-update-again").checked;
  modal.remove();
  if (disableChecks) {
    try {
      await eel.disableAutoUpdateCheck()();
      console.log("Auto-update check disabled");
    } catch (error) {
      console.error("Error disabling auto-update check:", error);
    }
  }
}

async function startUpdate() {
  await closeUpdateModal();

  const updateBtn = document.getElementById("update-btn");
  if (updateBtn && !updateBtn.classList.contains("active")) {
    window.updateProgress(0, "Starting update");
    await eel.update();
  }
}

// Show model downloads in the update progress bar. A real update takes over the bar.
let showingModelProgress = false;
let modelDownloadPollInFlight = false;
let modelDownloadTimer = null;
const MODEL_DOWNLOAD_ACTIVE_MS = 1000;
const MODEL_DOWNLOAD_IDLE_MS = 15000;

function scheduleModelDownloadPoll(delayMs) {
  if (modelDownloadTimer) clearTimeout(modelDownloadTimer);
  modelDownloadTimer = setTimeout(showModelDownloadProgress, delayMs);
}

async function showModelDownloadProgress() {
  modelDownloadTimer = null;
  if (modelDownloadPollInFlight) return;
  if (document.hidden) {
    scheduleModelDownloadPoll(MODEL_DOWNLOAD_IDLE_MS);
    return;
  }
  const updateBtn = document.getElementById("update-btn");
  if (updateBtn && updateBtn.classList.contains("active")) {
    scheduleModelDownloadPoll(MODEL_DOWNLOAD_IDLE_MS);
    return;
  }
  modelDownloadPollInFlight = true;
  let nextDelay = MODEL_DOWNLOAD_IDLE_MS;
  try {
    const state = await eel.getModelDownloadProgress()();
    if (document.hidden || document.getElementById("update-btn")?.classList.contains("active")) return;
    // The download worker may not have progress to report on its first tick.
    if (typeof modelDownloadInFlight !== "undefined" && modelDownloadInFlight) nextDelay = MODEL_DOWNLOAD_ACTIVE_MS;
    const progress = document.getElementById("update-progress");
    if (!state) {
      if (showingModelProgress && progress) progress.classList.add("d-none");
      showingModelProgress = false;
    } else {
      const [done, total] = state;
      showingModelProgress = true;
      nextDelay = MODEL_DOWNLOAD_ACTIVE_MS;
      if (progress) progress.classList.remove("d-none");
      const bar = document.getElementById("update-progress-bar");
      const label = document.getElementById("update-progress-label");
      const percent = document.getElementById("update-progress-percent");
      if (bar) bar.style.width = `${total ? (100 * done) / total : 100}%`;
      if (label) label.textContent = `Downloading models (${done}/${total})`;
      if (percent) percent.textContent = `${total ? Math.round((100 * done) / total) : 100}%`;
    }
  } catch (e) {
    nextDelay = MODEL_DOWNLOAD_IDLE_MS;
  } finally {
    modelDownloadPollInFlight = false;
    if (window.eel) scheduleModelDownloadPoll(nextDelay);
  }
}

document.addEventListener("DOMContentLoaded", function () {
  scheduleModelDownloadPoll(MODEL_DOWNLOAD_ACTIVE_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) scheduleModelDownloadPoll(0);
  });
  // Check for updates on startup (with a small delay to ensure eel is ready)
  setTimeout(() => {
    checkForUpdatesOnStartup();
  }, 1000);
});

//get the value of input elements like checkboxes, dropdown and textboxes
function getInputValueFromElement(ele) {
  if (!ele) return "";
  if (ele.tagName == "INPUT" && ele.type == "checkbox") {
    return ele.checked;
  } else if (ele.tagName == "INPUT" && ele.type == "text") {
    const value = ele.value;
    if (
      !value &&
      (ele.dataset.inputType == "float" || ele.dataset.inputType == "int")
    )
      return 0;
    if (!value) return "";
    if (ele.dataset.inputType == "int") return parseInt(value, 10);
    if (ele.dataset.inputType == "float") return parseFloat(value);
    return value;
  } else if (ele.tagName == "DIV" && ele.className.includes("custom-select")) {
    const value = getDropdownValue(ele);
    if (Array.isArray(value)) return value;
    return String(value).toLowerCase();
  } else if (ele.tagName == "SELECT") {
    return ele.value;
  } else if (ele.tagName == "DIV" && ele.className.includes("activity-timers")) {
    return readActivityTimers(ele);
  } else if (ele.tagName == "DIV" && ele.className.includes("multi-checklist")) {
    const inverted = ele.dataset.inverted === "true";
    const values = Array.from(ele.querySelectorAll(`input[type='checkbox']${inverted ? ":not(:checked)" : ":checked"}`)).map((x) => x.value);
    if (inverted && ele.id.startsWith("memory_match_disabled_rewards_")) {
      // A reward disabled for all boards is shown off here, but that is not this board's own
      // choice: keep it out of the saved list unless this board already had it off.
      const saved = Array.isArray(cachedSettings[ele.id]) ? cachedSettings[ele.id] : [];
      const globalList = document.getElementById("memory_match_disabled_rewards");
      const globallyDisabled = new Set(
        globalList ? Array.from(globalList.querySelectorAll("input[type='checkbox']:checked")).map((x) => x.value) : []
      );
      return values.filter((value) => saved.includes(value) || !globallyDisabled.has(value));
    }
    return values;
  } else if (ele.tagName == "INPUT" && ele.type == "range") {
    return ele.dataset.inputType == "float" ? parseFloat(ele.value) : parseInt(ele.value, 10);
  } else if (ele.tagName == "DIV" && ele.className.includes("keybind-input")) {
    return ele.dataset.keybind || "";
  }
}

function getInputValue(id) {
  const ele = document.getElementById(id);
  if (!ele) {
    console.error("Element not found:", id);
    return "";
  }
  return getInputValueFromElement(ele);
}

async function loadSettings() {
  return await eel.loadSettings()();
}

//result of the most recent loadAllSettings call, for pollers that shouldn't reread the settings files every tick
let cachedSettings = {};
let settingsRequest = 0;
let cachedRequest = 0;

async function loadAllSettings() {
  const request = ++settingsRequest;
  const settings = await eel.loadAllSettings()();
  // A slow read from the previous profile must not rewind the pollers' cache.
  if (request > cachedRequest) {
    cachedRequest = request;
    cachedSettings = settings;
  }
  return settings;
}

// A reward disabled for all boards stays off in every board's reward list. The board lists are
// inverted (a lit tile means the board may claim it), so only the display is changed here: the
// saved board list is left alone and the tile comes back if the reward is enabled globally again.
function syncMemoryMatchBoardRewardTiles() {
  const globalList = document.getElementById("memory_match_disabled_rewards");
  if (!globalList) return;
  const globallyDisabled = new Set(
    Array.from(globalList.querySelectorAll("input[type='checkbox']:checked")).map((input) => input.value)
  );
  document.querySelectorAll("[id^='memory_match_disabled_rewards_']").forEach((boardList) => {
    const saved = Array.isArray(cachedSettings[boardList.id]) ? cachedSettings[boardList.id] : [];
    boardList.querySelectorAll("input[type='checkbox']").forEach((input) => {
      input.checked = !saved.includes(input.value) && !globallyDisabled.has(input.value);
    });
  });
}

// Backend refreshes include both profile swaps and changes to the current profile.
window.refreshCurrentTabContent = async function (profile) {
  try {
    if (typeof invalidateAITokenPopups === "function") await invalidateAITokenPopups(profile);
    // First, so alarm writes stay off from the start of the switch until the new profile's alarms load.
    if (typeof restoreAlarms === "function") {
      await restoreAlarms();
    }

    // SSA Roller settings are profile data outside loadInputs; refresh them even
    // when another main tab is visible, since switchTab does not reload tab data.
    if (typeof restoreSsaRollerSettings === "function") {
      await restoreSsaRollerSettings();
    }
    if (typeof refreshToolStopHotkey === "function") await refreshToolStopHotkey();

    const activeSidebarTab = document.querySelector(".sidebar-item.active");
    const activeMainTab = activeSidebarTab
      ? activeSidebarTab.id.split("-")[0]
      : "home";

    // Refresh the visible tab first so the UI responds immediately; then refresh
    // hidden once-loaded tabs so opening one later does not show stale profile data.
    const loadActiveGatherTab = async () => {
      if (typeof switchGatherTab !== "function") return;
      const gatherTab =
        document.querySelector("#gather-placeholder .gather-tab-item.active") ||
        document.getElementById("field-1");
      if (gatherTab) await switchGatherTab(gatherTab);
    };

    const refreshHiddenTabs = async () => {
      const hiddenTabs = {
        gather: loadActiveGatherTab,
        collect: () => (typeof loadCollect === "function" ? loadCollect() : undefined),
        boost: () => (typeof loadBoost === "function" ? loadBoost() : undefined),
        quests: () => (typeof loadQuests === "function" ? loadQuests() : undefined),
        planters: () =>
          typeof loadPlanters === "function"
            ? loadPlanters({ saveDefaults: false })
            : undefined,
        config: () => {
          // The open page can be Task Rules or Profiles, which loadInputs doesn't fill in. This also
          // runs after most tasks, when a reload would only lose a rule that isn't saved yet
          const page = document.querySelector("#config-placeholder .config-tab-item.active");
          if (!page || configProfile === profile) return;
          configProfile = profile;
          return switchConfigTab(page);
        },
      };
      for (const [tab, load] of Object.entries(hiddenTabs)) {
        if (tab === activeMainTab) continue;
        try {
          await load();
        } catch (error) {
          console.error(`Error refreshing the ${tab} tab:`, error);
        }
      }
    };

    try {
      if (activeMainTab === "home" && typeof loadTasks === "function") {
        await loadTasks();
      } else if (activeMainTab === "gather" && typeof switchGatherTab === "function") {
        await loadActiveGatherTab();
      } else if (activeMainTab === "collect" && typeof loadCollect === "function") {
        await loadCollect();
      } else if (activeMainTab === "boost" && typeof loadBoost === "function") {
        await loadBoost();
      } else if (activeMainTab === "kill" && typeof loadKill === "function") {
        await loadKill();
      } else if (activeMainTab === "quests") {
        await loadQuests();
      } else if (activeMainTab === "planters" && typeof loadPlanters === "function") {
        await loadPlanters();
      } else if (activeMainTab === "config") {
        const activeConfigTab = document.querySelector("#config-placeholder .config-tab-item.active");
        if (activeConfigTab) {
          configProfile = profile;
          await switchConfigTab(activeConfigTab);
        } else {
          await loadConfig();
        }
      } else if (activeMainTab === "tools" && typeof switchToolsTab === "function") {
        const activeToolsTab = document.querySelector("#tools-placeholder .tools-tab-item.active");
        if (activeToolsTab) {
          switchToolsTab(activeToolsTab);
        } else {
          const defaultToolsTab = document.getElementById("tools-autoclicker");
          if (defaultToolsTab) switchToolsTab(defaultToolsTab);
        }
      }
    } finally {
      // Even if the visible tab fails, hidden tabs must not keep the old profile's values.
      await refreshHiddenTabs();
    }
  } catch (error) {
    console.error("Error refreshing active tab content:", error);
  }
};
eel.expose(window.refreshCurrentTabContent, "refreshCurrentTabContent");
//tell the user a setting wasn't saved and put the saved value back in its input,
//so the GUI never shows a value the macro isn't using
async function rejectSettingChange(id, reason) {
  console.error(`Could not save ${id}: ${reason}`);
  try {
    const settings = await loadAllSettings();
    if (id in settings) loadInputs({ [id]: settings[id] });
  } catch (error) {
    console.error(`Could not reload ${id}:`, error);
  }
  const title = document.getElementById(id)?.closest("form")?.querySelector("label")?.textContent?.trim();
  alert(`${title || id} was not saved: ${reason}`);
}

//save one setting value; on failure the user is told and the saved value is shown again
async function saveSettingValue(type, id, value) {
  let result;
  try {
    result = await eel.applyMacroProfileChange(type, id, value)();
  } catch (error) {
    result = { ok: false, error: { reason: String(error?.errorText || error) } };
  }
  if (!result.ok) await rejectSettingChange(id, result.error.reason);
  return result.ok;
}

//saves still running, so switching profiles can wait for them and they can't end up in the new profile
let settingSaves = Promise.resolve();
//a hotbar slot is checked, saved and matched with the other slot settings before the next one starts
let hotbarSlotSaves = Promise.resolve();

async function finishSettingSaves() {
  for (let saves; saves !== settingSaves; ) await (saves = settingSaves);
}

function trackSave(save) {
  settingSaves = Promise.allSettled([settingSaves, save]);
  return save;
}

//save the setting
//element
//type: setting type, eg: profile, general
function saveSetting(ele, type) {
  return trackSave(saveSettingNow(ele, type));
}

async function saveSettingNow(ele, type) {
  //apply element binding (only for checkboxes)
  if (ele.dataset && ele.dataset.inputBind) {
    const bindTargetId = ele.dataset.inputBind;
    const bindTarget = document.getElementById(bindTargetId);
    if (ele.checked) {
      bindTarget.checked = false;
      try { await eel.saveProfileSetting(bindTargetId, false)(); } catch (e) { /* ignore */ }
    }
  }
  const id = ele.dataset && ele.dataset.settingId ? ele.dataset.settingId : ele.id;
  const value = ele.dataset && ele.dataset.settingId ? getInputValueFromElement(ele) : getInputValue(id);
  // Enforce limits for specific settings before saving
  let valueToSave = value;
  if (type == "general" && (id === "max_cannon_attempts" || id === "cannon_hive_resync_attempts")) {
    // Ensure numeric and clamp cannon retry settings.
    let n = parseInt(value, 10);
    const min = id === "cannon_hive_resync_attempts" ? 0 : 1;
    if (Number.isNaN(n)) n = min;
    if (n < min) n = min;
    if (n > 25) n = 25;
    const maxCannonInput = document.getElementById("max_cannon_attempts");
    const hiveResyncInput = document.getElementById("cannon_hive_resync_attempts");
    if (id === "cannon_hive_resync_attempts") {
      const maxAttempts = parseInt(maxCannonInput?.value, 10);
      if (!Number.isNaN(maxAttempts) && n >= maxAttempts) n = Math.max(0, maxAttempts - 1);
    } else if (hiveResyncInput) {
      let hiveResyncAttempts = parseInt(hiveResyncInput.value, 10);
      if (Number.isNaN(hiveResyncAttempts)) hiveResyncAttempts = 0;
      if (hiveResyncAttempts >= n) {
        hiveResyncAttempts = Math.max(0, n - 1);
        hiveResyncInput.value = hiveResyncAttempts;
        try { await eel.saveGeneralSetting("cannon_hive_resync_attempts", hiveResyncAttempts)(); } catch (e) { /* ignore */ }
      }
    }
    valueToSave = n;
    // Update the displayed input to reflect clamped value
    const inputEl = document.getElementById(id);
    if (inputEl) inputEl.value = n;
  }

  if (id === "discord_user_id") {
    // Discord can only ping an ID. A pasted mention such as <@123> holds one too.
    valueToSave = String(value).trim().replace(/^<@!?(\d+)>$/, "$1");
    if (valueToSave && !/^\d{17,20}$/.test(valueToSave)) {
      await rejectSettingChange(id, "enter your numeric Discord user ID (17 to 20 digits), not your username. To get it, use /id in the Fuzzy Macro Discord server. Or turn on Developer Mode in Discord's settings, then right-click your name and choose Copy User ID.");
      return false;
    }
    ele.value = valueToSave;
  }

  if (
    (ele.dataset.inputType == "int" || ele.dataset.inputType == "float") &&
    !Number.isFinite(valueToSave)
  ) {
    await rejectSettingChange(id, "enter a number");
    return false;
  }

  const saveValue = async () => (type != "profile" && type != "general") || saveSettingValue(type, id, valueToSave);
  if (typeof syncHotbarSlots === "function" && /_slot$|^hotbar\d_(item|from_inventory)$|^AFB_(slot|dice)/.test(id)) {
    const save = hotbarSlotSaves.then(async () => {
      const conflict = sprinklerSlotConflict(await loadAllSettings(), id, valueToSave);
      if (conflict) {
        await rejectSettingChange(id, conflict);
        return false;
      }
      if (!(await saveValue())) return false;
      await syncHotbarSlots(id);
      return true;
    });
    hotbarSlotSaves = save.catch(() => {});
    if (!(await save)) return false;
  } else if (!(await saveValue())) {
    return false;
  }

  if (id === "memory_match_disabled_rewards" || id.startsWith("memory_match_disabled_rewards_")) {
    // Keep the saved-list cache in step, then re-derive the board tiles from it and the global list.
    cachedSettings[id] = valueToSave;
    syncMemoryMatchBoardRewardTiles();
    refreshRewardPicker();
  }

  // every other control for this setting shows the new value too
  const copies = document.querySelectorAll(`[data-setting-id="${id}"]`);
  if (copies.length) {
    [document.getElementById(id), ...copies].forEach(boundEle => {
      if (!boundEle || boundEle === ele) return;
      if (boundEle.type == "checkbox") {
        boundEle.checked = ele.checked;
      } else if (boundEle.className.includes("custom-select")) {
        setDropdownValue(boundEle, valueToSave);
      } else {
        boundEle.value = ele.value;
      }
    });
  }
  return true;
}

//returns a object based on the settings
//proprties: an array of property names
//note: element corresponding to the property must have the same id as that property
function generateSettingObject(properties) {
  let out = {};
  properties.forEach((x) => {
    out[x] = getInputValue(x);
  });
  return out;
}

eel.expose(loadInputs);
// Whether Beesmas is on, shown in the heading of the Beesmas sections in Config and Collect
const BEESMAS_STATUS = `<span class="beesmas-status"></span>`;
let beesmasOn; // undefined until the app answers

// Bee Bear is only in the game during Beesmas
function taskOutOfSeason(taskId, settings) {
  return taskId === "quest_bee_bear" && beesmasOn === false && !settings.beesmas_override;
}

function showBeesmasStatus() {
  if (beesmasOn === undefined) return;
  const forced = document.getElementById("beesmas_override")?.checked;
  let text;
  if (beesmasOn) text = "Beesmas is on. You don't need Force Beesmas On.";
  else if (forced) text = "Beesmas is off, but you forced it on";
  else text = "Beesmas is off. The macro skips its collect tasks.";
  document.body.classList.toggle("beesmas-off", !beesmasOn && !forced);
  if (typeof refreshTaskCards === "function") refreshTaskCards();
  document.querySelectorAll(".beesmas-status").forEach((ele) => {
    ele.textContent = text;
    ele.dataset.on = Boolean(beesmasOn || forced);
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  if (!window.eel) return;
  beesmasOn = await eel.getBeesmasOn()();
  showBeesmasStatus();
  if (beesmasOn) return;
  loadTasks(); // Home and Task Rules may have been drawn before the answer
  refreshTaskRulePicker();
});
document.addEventListener("change", (event) => {
  if (event.target.id !== "beesmas_override") return;
  showBeesmasStatus();
  refreshTaskRulePicker();
});

// The task list beside Force Beesmas On. Drawing it again would lose a rule that is still being typed.
async function refreshTaskRulePicker() {
  await finishSettingSaves();
  if (!openRuleEditor) await loadTaskRules();
}

function loadInputs(obj, save = "") {
  function setInputElementValue(ele, v) {
    if (ele.type == "checkbox") {
      ele.checked = v;
    } else if (ele.tagName == "SELECT") {
      ele.value = v;
    } else if (ele.className.includes("custom-select")) {
      setDropdownValue(ele, v);
      // this is the saved value now, not one fillHotbarItems put there
      delete ele.dataset.filled;
    } else if (ele.className.includes("keybind-input")) {
      const keybind = normalizeKeybindString(v);
      ele.dataset.keybind = keybind;
      const displayText = keybind ? keybindDisplayText(keybind) : "Click to record";
      ele.querySelector(".keybind-display").textContent = displayText;
    } else if (ele.className.includes("activity-timers")) {
      showActivityTimers(ele, v);
    } else if (ele.className.includes("multi-checklist")) {
      let selected = Array.isArray(v) ? v : [];
      if (!Array.isArray(v) && typeof v === "string") {
        try {
          const parsed = JSON.parse(v.replaceAll("'", '"'));
          selected = Array.isArray(parsed) ? parsed : [];
        } catch (error) {
          selected = v.split(",").map((value) => value.trim()).filter(Boolean);
        }
      }
      const inverted = ele.dataset.inverted === "true";
      Array.from(ele.querySelectorAll("input[type='checkbox']")).forEach((input) => {
        input.checked = selected.includes(input.value) !== inverted;
      });
    } else {
      ele.value = v;
    }
  }

  const entries = obj && typeof obj === "object" ? Object.entries(obj) : [];
  const boundBySettingId = new Map();
  if (entries.length > 0) {
    document.querySelectorAll("[data-setting-id]").forEach((boundEle) => {
      const settingId = boundEle.dataset.settingId;
      let list = boundBySettingId.get(settingId);
      if (!list) {
        list = [];
        boundBySettingId.set(settingId, list);
      }
      list.push(boundEle);
    });
  }

  runWithBatchedDependentFields(() => {
    for (const [k, v] of entries) {
      if (k === "gui_theme") {
        applyTheme(v);
      } else if (k === "font_scale") {
        applyFontScale(v);
      } else if (k === "gui_font") {
        applyFont(v);
      }
      // loadInputs can receive a full new profile (gui.py updateGUI) while cachedSettings still
      // holds the old one. Refresh only the Memory Match lists present in obj so the sync and the
      // save filter see the profile being loaded; partial obj objects never wipe absent lists.
      // Server Finder reads its gear from there too.
      if (
        v !== undefined &&
        (k === "memory_match_disabled_rewards" || k.startsWith("memory_match_disabled_rewards_") || k === "server_finder_gear")
      ) {
        cachedSettings[k] = v;
      }
      const ele = document.getElementById(k);
      if (ele) setInputElementValue(ele, v);

      const bound = boundBySettingId.get(k);
      if (bound) {
        for (const boundEle of bound) {
          if (boundEle !== ele) setInputElementValue(boundEle, v);
        }
      }
    }
    if (typeof fillHotbarItems === "function") fillHotbarItems();
  });
  syncMemoryMatchBoardRewardTiles();
  showBeesmasStatus();
  if (typeof refreshTaskCards === "function") refreshTaskCards();
  if (typeof refreshRewardPicker === "function") refreshRewardPicker();
  if (obj?.planters_mode !== undefined && typeof refreshPlanterForecast === "function") refreshPlanterForecast();
  if (save == "profile") {
    eel.saveDictProfileSettings(obj);
  }
  loadCustomColors(obj);
  try { updateDependentFields(); } catch (e) { /* ignore */ }

  // Ensure the beta commit input is never pre-filled from saved settings
  const betaEl = document.getElementById("beta_commit_hash");
  if (betaEl) betaEl.value = "";
  if (typeof renderServerFinder === "function" && document.getElementById("server-finder-list")) renderServerFinder();
}

let dependentFieldsBatchDepth = 0;

function runWithBatchedDependentFields(fn) {
  dependentFieldsBatchDepth += 1;
  try {
    fn();
  } finally {
    dependentFieldsBatchDepth -= 1;
  }
}

// Show/hide inputs that depend on other settings (sub-settings, Always Rejoin, boost hotbar, planters) and what the pages say about them
function updateDependentFields() {
  if (dependentFieldsBatchDepth > 0) return;
  updateSubSettings();
  updateStartLocations();
  updateHiveSlotFields();
  updateQuestCards();
  updateBoostHotbarIcons();
  updatePlanterPage();
  refreshBuffItems();
}

// Sub-settings (see withSubSettings) are only shown while they do something
function updateSubSettings() {
  document.querySelectorAll(".sub-settings").forEach((group) => {
    group.hidden = !Object.entries(JSON.parse(group.dataset.when)).every(([id, wanted]) =>
      settingMatches(getInputValueFromElement(document.getElementById(id)), wanted));
  });
}

document.addEventListener("change", updateSubSettings);

// ms walked from a field's center to its edges: [up and down, left and right], as in startLocationDimensions in game_data.py
const fieldWalkTimes = {
  "sunflower": [1250, 2000],
  "dandelion": [2500, 1000],
  "mushroom": [1250, 1750],
  "blue flower": [2750, 750],
  "clover": [2000, 1500],
  "strawberry": [1500, 2000],
  "spider": [2000, 2000],
  "bamboo": [3000, 1250],
  "pineapple": [1750, 3000],
  "stump": [1500, 1500],
  "cactus": [1500, 2500],
  "pumpkin": [1500, 2500],
  "pine tree": [2500, 1700],
  "rose": [2500, 1500],
  "mountain top": [2250, 1500],
  "pepper": [1500, 2250],
  "coconut": [1500, 2250],
};

// where a start location and distance put the player, in flowers: "6 flowers right and 5 down". Empty for the center and the Hive Hub
function startLocationFlowers(field, location, distance) {
  const times = fieldWalkTimes[field];
  if (!times) return "";
  // the times are for 18 studs a second, and a flower is 3.908 studs wide
  const [length, width] = times.map((ms) => Math.max(1, Math.round(ms * 0.018 * distance / 10 / 3.908)));
  const side = location.match(/left|right/)?.[0];
  const way = /upper|top/.test(location) ? "up" : /lower|bottom/.test(location) ? "down" : "";
  const parts = [side && [width, side], way && [length, way]].filter(Boolean);
  return parts.map(([count, word], i) => `${count}${i ? "" : count === 1 ? " flower" : " flowers"} ${word}`).join(" and ");
}

// say what the start location settings add up to (see settingStartLocation)
function updateStartLocations() {
  const value = (id) => String(getDropdownValue(document.getElementById(id)));
  document.querySelectorAll("[data-start-name]").forEach((ele) => {
    ele.textContent = toTitleCase(value(ele.dataset.startName));
  });
  document.querySelectorAll("[data-start-flowers]").forEach((ele) => {
    const [location, distance, field] = JSON.parse(ele.dataset.startFlowers).map(value);
    const flowers = startLocationFlowers(field, location, Number(distance));
    ele.textContent = flowers && `Starts ${flowers}`;
  });
}

// With Always Rejoin off the macro never claims a hive at startup, so the user sets their hive slot instead of a preferred one
function updateHiveSlotFields() {
  const alwaysRejoin = document.getElementById("always_rejoin");
  if (!alwaysRejoin) return;
  const show = (id, visible) => {
    const form = document.getElementById(id)?.closest("form");
    if (form) form.style.display = visible ? "flex" : "none";
  };
  show("preferred_hive_slot", alwaysRejoin.checked);
  show("hive_number", !alwaysRejoin.checked);
}
/*
=============================================
Utils
=============================================
*/

//keypress filter for numeric textboxes: enforces data-input-limit and int/float characters
function textboxRestriction(ele, evt) {
  var charCode = evt.which ? evt.which : evt.keyCode;
  const selected = (ele.selectionEnd ?? 0) - (ele.selectionStart ?? 0);
  if (ele.dataset.inputLimit != 0 && ele.value.length - selected >= ele.dataset.inputLimit)
    return false;
  if (ele.dataset.inputType == "float") {
    //a minus sign is only allowed first, and only on inputs that opt in
    if (charCode == 45) {
      //a minus inside the selection is being replaced, so only look at the rest
      return ele.dataset.allowNegative == "1" && ele.selectionStart === 0 && !ele.value.slice(ele.selectionEnd).includes("-");
    }
    //nothing goes in front of the minus sign, or "-2" could become "1-2"
    if (ele.value.startsWith("-") && ele.selectionStart === 0 && ele.selectionEnd === 0) return false;
    if (charCode == 46) {
      //only one . is allowed, but one inside the selection is being replaced
      return !(ele.value.slice(0, ele.selectionStart) + ele.value.slice(ele.selectionEnd)).includes(".");
    } else {
      if (charCode > 31 && (charCode < 48 || charCode > 57)) return false;
    }
    return true;
  } else if (ele.dataset.inputType == "int") {
    return !(charCode > 31 && (charCode < 48 || charCode > 57));
  }
}

// Custom theme colours: each is a hex textbox with a picker beside it. The boxes show the colours of the
// theme in use, or the last custom colours when Custom is on. Editing one on another theme switches to Custom.
function showThemeColors() {
  const custom = document.documentElement.dataset.theme === "custom";
  const colors = custom ? readCustomColors() : currentThemeColors();
  for (const id of Object.keys(CUSTOM_THEME_COLORS)) {
    const box = document.getElementById(id);
    if (!box) return; // the config tab isn't built yet
    const picker = document.querySelector(`[data-color-for="${id}"]`);
    box.value = picker.value = colors[id];
    box.setAttribute("aria-invalid", "false");
    box.title = "";
  }
}

// Settings that were just loaded become the remembered custom colours.
function loadCustomColors(settings) {
  const colors = readCustomColors();
  for (const id of Object.keys(CUSTOM_THEME_COLORS)) {
    if (HEX_COLOR.test(settings[id])) colors[id] = normalizeHex(settings[id]);
  }
  setCustomColors(colors);
  showThemeColors();
}

// Save a typed colour once it is six hex digits. Until then the last saved colour stays in use.
// On another theme, that theme's colours with this edit become the Custom theme.
async function saveCustomColor(box) {
  const valid = HEX_COLOR.test(box.value.trim());
  box.setAttribute("aria-invalid", String(!valid));
  box.title = valid ? "" : "Enter six hex digits, like #00FF00";
  if (!valid) return;
  box.value = normalizeHex(box.value);
  const custom = document.documentElement.dataset.theme === "custom";
  setCustomColors({ ...(custom ? readCustomColors() : currentThemeColors()), [box.id]: box.value });
  if (custom) {
    document.querySelector(`[data-color-for="${box.id}"]`).value = box.value;
    return saveSetting(box, "general");
  }
  const dropdown = document.getElementById("gui_theme");
  setDropdownValue(dropdown, "Custom");
  applyTheme(getDropdownValue(dropdown));
  showThemeColors();
  await saveSetting(dropdown, "general");
  for (const id of Object.keys(CUSTOM_THEME_COLORS)) await saveSetting(document.getElementById(id), "general");
}

function pickCustomColor(picker) {
  const box = document.getElementById(picker.dataset.colorFor);
  box.value = picker.value;
  saveCustomColor(box);
}

const keybindModifierOrder = ["Ctrl", "Alt", "Shift", "Cmd"];
const keybindIds = [
  "start_keybind",
  "pause_keybind",
  "stop_keybind",
  "alt_material_keybind",
  "hotbar_buff_start_keybind",
  "autoclicker_keybind",
  "auto_gifted_basic_bee_start_keybind",
];
const keybindLabels = {
  start_keybind: "Start Macro",
  pause_keybind: "Pause/Resume Macro",
  stop_keybind: "Stop Macro",
  alt_material_keybind: "Request Alt Materials",
  hotbar_buff_start_keybind: "Start Hotbar Buff",
  autoclicker_keybind: "Start Auto Clicker",
  auto_gifted_basic_bee_start_keybind: "Start Auto Gifted Basic Bee",
};
// These keys are generated by the macro while it runs. They cannot safely be
// used as a hotkey's non-modifier key, even when combined with modifiers.
const macroReservedKeybindKeys = new Set([
  "A", "D", "E", "F", "I", "O", "R", "S", "W",
  "Space", "Enter", "Escape", "PageUp", "PageDown", "F7",
  ",", ".", "\\", ...Array.from({ length: 10 }, (_, index) => String(index)),
]);
const browserReservedKeybindKeys = new Set(["F5", "F11", "F12"]);
const browserOrAppReservedKeybinds = new Set([
  "Ctrl+L", "Ctrl+N", "Ctrl+O", "Ctrl+P", "Ctrl+R", "Ctrl+S", "Ctrl+T", "Ctrl+W",
  "Ctrl+Shift+C", "Ctrl+Shift+I", "Ctrl+Shift+J", "Ctrl+Shift+N", "Ctrl+Shift+P", "Ctrl+Shift+T",
  "Cmd+H", "Cmd+L", "Cmd+M", "Cmd+N", "Cmd+O", "Cmd+P", "Cmd+Q", "Cmd+R", "Cmd+S", "Cmd+Space", "Cmd+T", "Cmd+W",
  "Alt+F4", "Alt+Tab", "Cmd+Tab",
]);

function normalizeKeybindKey(key) {
  if (!key) return "";
  const aliases = {
    " ": "Space",
    Spacebar: "Space",
    Control: "Ctrl",
    Option: "Alt",
    AltGraph: "Alt",
    Meta: "Cmd",
    Command: "Cmd",
    Esc: "Escape",
    Del: "Delete",
  };
  if (aliases[key]) return aliases[key];
  if (/^F\d{1,2}$/i.test(key)) return key.toUpperCase();
  if (key.length === 1) return key.toUpperCase();
  return key;
}

function keybindKeyFromEvent(event) {
  if (!event) return "";
  const code = event.code || "";
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (/^Digit\d$/.test(code)) return code.slice(5);
  if (/^Numpad\d$/.test(code)) return code;
  if (/^F\d{1,2}$/.test(code)) return code;
  return normalizeKeybindKey(event.key);
}

function sortKeybindKeys(keys) {
  const uniqueKeys = Array.from(new Set(keys.filter((key) => key && key !== "Fn")));
  const modifiers = keybindModifierOrder.filter((key) => uniqueKeys.includes(key));
  const normalKeys = uniqueKeys
    .filter((key) => !keybindModifierOrder.includes(key))
    .sort();
  return modifiers.concat(normalKeys);
}

function normalizeKeybindString(keybind) {
  return sortKeybindKeys(
    String(keybind || "")
      .split("+")
      .map((key) => normalizeKeybindKey(key.trim()))
  ).join("+");
}

function keybindDisplayText(keybind) {
  return normalizeKeybindString(keybind).replace(/\+/g, " + ");
}

function keybindFromEvent(event) {
  const keys = [];
  if (event.ctrlKey) keys.push("Ctrl");
  if (event.altKey) keys.push("Alt");
  if (event.shiftKey) keys.push("Shift");
  if (event.metaKey) keys.push("Cmd");

  const mainKey = keybindKeyFromEvent(event);
  if (!keybindModifierOrder.includes(mainKey)) keys.push(mainKey);
  return sortKeybindKeys(keys).join("+");
}

function getKeybindConflict(keybind, currentId) {
  const alarmKeybindIds = Array.from(document.querySelectorAll("[data-trigger-function^='saveAlarmKeybind']")).map((element) => element.id);
  return [...keybindIds, ...alarmKeybindIds].find((id) => {
    if (id === currentId) return false;
    const other = normalizeKeybindString(document.getElementById(id)?.dataset.keybind);
    if (other === keybind) return true;
    // Only the stop keybind outranks another keybind, so no other pair can shadow one.
    if (id !== "stop_keybind" && currentId !== "stop_keybind") return false;

    // The listener ignores empty fields, including those produced by a recorded literal "+".
    const recorded = normalizeKeybindString(keybind);
    const stop = currentId === "stop_keybind" ? recorded : id === "stop_keybind" ? other : "";
    const action = currentId === "stop_keybind" ? other : recorded;
    // Stop takes priority even when extra keys for Start, Pause, a tool or an alarm are held.
    const actionKeys = action.split("+");
    return Boolean(stop) && stop.split("+").every((key) => actionKeys.includes(key));
  });
}

function keybindValidationError(keybind, currentId) {
  const keys = keybind.split("+").filter(Boolean);
  const nonModifierKeys = keys.filter((key) => !keybindModifierOrder.includes(key));
  if (!nonModifierKeys.length) return "Include a non-modifier key in the keybind.";

  const conflictId = getKeybindConflict(keybind, currentId);
  if (conflictId) return `That keybind conflicts with ${keybindLabels[conflictId] || "an alarm"}.`;

  if (nonModifierKeys.some((key) => macroReservedKeybindKeys.has(key))) {
    return "That key is used by the macro while it runs. Choose a different keybind.";
  }
  if (nonModifierKeys.some((key) => browserReservedKeybindKeys.has(key)) ||
      browserOrAppReservedKeybinds.has(keybind)) {
    return "That shortcut is reserved by the browser or operating system. Choose a different keybind.";
  }
  return "";
}

async function saveKeybind(element, keybind) {
  element.dataset.keybind = keybind;
  element.querySelector(".keybind-display").textContent = keybind
    ? keybindDisplayText(keybind)
    : "Click to record";
  const triggerFunction = element.getAttribute("data-trigger-function");
  if (triggerFunction) {
    try {
      const functionCall = triggerFunction.replace("this", "element");
      await eval(functionCall);
    } catch (error) {
      console.error("Failed to save keybind:", error);
    }
  }
  await updateKeybindDisplay();
}

async function clearKeybind(elementId, event) {
  if (event) {
    event.preventDefault();
    event.stopPropagation();
  }
  const element = document.getElementById(elementId);
  if (!element) return;
  if (keybindRecording) stopKeybindRecording();
  await saveKeybind(element, "");
}

// Function to check if current key combination matches a configured keybind
function isConfiguredKeybind(event) {
  const configured = keybindIds.map((id) =>
    normalizeKeybindString(document.getElementById(id)?.dataset.keybind)
  );
  return configured.some(Boolean) && configured.includes(keybindFromEvent(event));
}

window.addEventListener("keydown", (event) => {
  // Block F5, F12, DevTools (Ctrl+Shift+I), the console (Ctrl+Shift+J) and ALL configured keybinds
  if (
    ["F5", "F12"].includes(event.key) ||
    (event.ctrlKey && event.shiftKey && (event.key == "I" || event.key == "J")) ||
    isConfiguredKeybind(event)
  ) {
    event.preventDefault();
    event.stopPropagation();
    return false;
  }
});

// Ignore Enter in settings textboxes so it can't submit/reload a surrounding form.
document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.isComposing) return;
  const target = event.target;
  if (!(target instanceof HTMLInputElement) || target.type !== "text") return;
  if (!target.classList.contains("textbox")) return;
  event.preventDefault();
  target.blur();
});

/*
=============================================
Custom Select
=============================================
*/
dropdownOpen = false;
function isMultiSelectDropdown(ele) {
  return ele?.dataset?.multiple === "true";
}

function getDropdownMaxSelections(ele) {
  const maxSelections = Number(ele?.dataset?.maxSelections || 0);
  return Number.isFinite(maxSelections) && maxSelections > 0 ? maxSelections : 0;
}

function normalizeDropdownOptionValue(value) {
  if (typeof value === "number") return value;
  const text = String(value ?? "").trim();
  if (text === "") return "";
  const numeric = Number(text);
  return Number.isNaN(numeric) ? text.toLowerCase() : numeric;
}

function normalizeDropdownMultiValue(value) {
  if (Array.isArray(value)) {
    return value.map(normalizeDropdownOptionValue).filter((item) => item !== "");
  }
  if (value === null || value === undefined || value === "" || value === "none") {
    return [];
  }
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed || trimmed === "0") return [];
    if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) {
          return parsed.map(normalizeDropdownOptionValue).filter((item) => item !== "");
        }
      } catch (e) {
        // fall through and treat as scalar
      }
    }
    if (trimmed.includes(",")) {
      return trimmed
        .split(",")
        .map(normalizeDropdownOptionValue)
        .filter((item) => item !== "");
    }
  }
  const normalized = normalizeDropdownOptionValue(value);
  return normalized === 0 || normalized === "0" || normalized === "" ? [] : [normalized];
}

function updateMultiDropdownDisplay(parentEle, values) {
  let normalizedValues = normalizeDropdownMultiValue(values);
  const maxSelections = getDropdownMaxSelections(parentEle);
  if (maxSelections && normalizedValues.length > maxSelections) {
    normalizedValues = normalizedValues.slice(0, maxSelections);
  }
  const selectEle = parentEle.children[0].children[0];
  const optionsEle = parentEle.children[1].children[0];
  const selectedLabels = [];

  Array.from(optionsEle.children).forEach((option) => {
    const optionValue = normalizeDropdownOptionValue(option.dataset.value);
    const isSelected = normalizedValues.some((value) => value == optionValue);
    option.classList.toggle("selected", isSelected);
    if (isSelected) {
      selectedLabels.push(option.textContent.trim());
    }
  });

  selectEle.dataset.value = JSON.stringify(normalizedValues);
  selectEle.innerHTML = selectedLabels.length ? selectedLabels.join(", ") : "None";
  try { updateDependentFields(); } catch (e) { /* ignore */ }
}

//pass an optionEle to set the select-area
function updateDropDownDisplay(optionEle) {
  const parentEle = optionEle.parentElement.parentElement.parentElement;
  if (isMultiSelectDropdown(parentEle)) {
    const currentValues = normalizeDropdownMultiValue(getDropdownValue(parentEle));
    const optionValue = normalizeDropdownOptionValue(optionEle.dataset.value);
    const isSelected = currentValues.some((value) => value == optionValue);
    const maxSelections = getDropdownMaxSelections(parentEle);
    if (!isSelected && maxSelections && currentValues.length >= maxSelections) {
      updateMultiDropdownDisplay(parentEle, currentValues);
      return;
    }
    const nextValues = currentValues.some((value) => value == optionValue)
      ? currentValues.filter((value) => value != optionValue)
      : [...currentValues, optionValue];
    updateMultiDropdownDisplay(parentEle, nextValues);
    return;
  }
  const selectEle = parentEle.children[0].children[0];
  selectEle.dataset.value = optionEle.dataset.value;
  selectEle.innerHTML = optionEle.innerHTML;
  selectEle.title = "";
  markChoice(parentEle);
  // Ensure dependent fields reflect this change
  try { updateDependentFields(); } catch (e) { /* ignore */ }
}

//options that are always on show (see choicesHTML) have the picked one marked, and Tab goes to it
function markChoice(ele) {
  if (!ele.classList.contains("choices")) return;
  const options = Array.from(ele.children[1].children[0].children);
  const picked = options.find((x) => x.dataset.value === String(getDropdownValue(ele)));
  options.forEach((x) => {
    x.classList.toggle("selected", x === picked);
    x.setAttribute("aria-checked", x === picked);
    x.tabIndex = x === (picked || options[0]) ? 0 : -1;
  });
}

//arrows only move between the options, because picking one saves it. Enter and Space pick, as on any button
function choiceKeydown(event) {
  const option = event.target.closest?.(".choices .option");
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  if (!option || !step || keybindRecording || event.ctrlKey || event.metaKey || event.altKey) return;
  event.preventDefault();
  const options = Array.from(option.parentElement.children);
  // up and down move a row on the start location pad
  const vertical = event.key === "ArrowUp" || event.key === "ArrowDown";
  const move = vertical && option.closest(".choice-pad") ? step * 3 : step;
  options[(options.indexOf(option) + move + options.length) % options.length].focus();
}

function dropdownClicked(event) {
  const target = event.target;
  const selectArea = target.closest?.(".select-area");
  const dropdownOption = target.closest?.(".custom-select .option");
  if (target.matches?.(".dropdown-search")) return; //it only shows while the menu is open
  if (selectArea) {
    const parent = selectArea.parentElement;
    const optionsEle = parent.children[1].children[0];
    closeAllDropdowns(optionsEle); //close all other dropdowns
    if (dropdownOpen !== optionsEle) {
      dropdownOpen = optionsEle;
      optionsEle.style.display = "block";
      selectArea.setAttribute("aria-expanded", "true");
      const currValue = parent.children[0].children[0].dataset.value;
      if (isMultiSelectDropdown(parent)) {
        const selectedValues = normalizeDropdownMultiValue(currValue);
        Array.from(optionsEle.children).forEach((x) => {
          const optionValue = normalizeDropdownOptionValue(x.dataset.value);
          x.classList.toggle(
            "selected",
            selectedValues.some((value) => value == optionValue)
          );
        });
      } else {
        Array.from(optionsEle.children).forEach((x) => {
          x.dataset.value == currValue
            ? x.classList.add("selected")
            : x.classList.remove("selected");
        });
      }
      const search = selectArea.querySelector(".dropdown-search");
      if (search) {
        search.value = "";
        filterDropdown(search);
        search.focus();
      }
      //check if its going below the screen and render the menu above
      parent.style.transform = "none";
      optionsEle.style.transform = "none";
      selectArea.style.transform = "none";
      const height = optionsEle.getBoundingClientRect().height;
      const y = optionsEle.getBoundingClientRect().top;
      if (height + y > window.innerHeight && y > height) {
        parent.style.transform = "rotate(180deg)"; //render the dropdown menu above
        optionsEle.style.transform = "rotate(180deg)";
        selectArea.style.transform = "rotate(180deg)";
      }
    } else {
      closeAllDropdowns();
      dropdownOpen = false;
    }
    return;
  }

  if (dropdownOption?.getAttribute("aria-disabled") === "true") return;

  if (dropdownOption) {
    const parentEle = dropdownOption.parentElement.parentElement.parentElement;
    const isMulti = isMultiSelectDropdown(parentEle);
    if (!isMulti) closeAllDropdowns();
    updateDropDownDisplay(dropdownOption);
    if (parentEle.id === "gui_theme") {
      applyTheme(getDropdownValue(parentEle));
      showThemeColors();
    } else if (parentEle.id === "font_scale") {
      applyFontScale(getDropdownValue(parentEle));
    } else if (parentEle.id === "gui_font") {
      applyFont(getDropdownValue(parentEle));
    }
    let funcParams = parentEle.dataset.onchange.replace("this", "parentEle");
    eval(funcParams);
    if (!isMulti) dropdownOpen = false;
    return;
  }

  closeAllDropdowns();
  dropdownOpen = false;
}

function getDropdownValue(ele) {
  const value = ele.children[0].children[0].dataset.value;
  if (isMultiSelectDropdown(ele)) {
    return normalizeDropdownMultiValue(value);
  }
  return value;
}

function setDropdownValue(ele, value) {
  if (isMultiSelectDropdown(ele)) {
    updateMultiDropdownDisplay(ele, value);
    return;
  }
  const options = Array.from(ele.children[1].children[0].children);
  // option values are stored trimmed and lowercased (see buildInput)
  const normalize = (v) => String(v ?? "").trim().toLowerCase();
  const findOption = (v) => options.find((x) => normalize(x.dataset.value) == normalize(v));

  let option = findOption(value);
  if (!option && normalize(value) === "") {
    // never saved: show the default instead of the "None" placeholder
    option = (ele.dataset.default && findOption(ele.dataset.default)) || options[0];
  }
  // pattern lists leave out a color's AI pattern where it doesn't fit the field, and the macro runs Mixed AI there
  if (!option && normalize(value) in AI_TOKEN_ORDERS) option = findOption("fuzzy_ai_gather");
  if (option) {
    updateDropDownDisplay(option);
    return;
  }
  if (normalize(value) === "") return;

  // The saved value isn't in the list (e.g. a deleted pattern). Show it as it is rather than
  // another option, so the GUI matches what the macro uses, and keep it as the value.
  const selectEle = ele.children[0].children[0];
  selectEle.dataset.value = value;
  selectEle.textContent = options.length ? `${value} (not found)` : String(value);
  selectEle.title = options.length ? "This saved value isn't one of the options. Choose one to replace it." : "";
  markChoice(ele);
  try { updateDependentFields(); } catch (e) { /* ignore */ }
}
//close all other dropdown menus
//if ele is undefined, close all menus
function closeAllDropdowns(ele) {
  Array.from(document.getElementsByClassName("select-menu")).forEach((x) => {
    if (ele === x) return;
    x.style.display = "none";
    const selectArea = x.parentElement.previousElementSibling;
    const search = selectArea.querySelector(".dropdown-search");
    if (search && search === document.activeElement) selectArea.focus(); //the search box is about to be hidden
    selectArea.setAttribute("aria-expanded", "false");
    (search || selectArea).removeAttribute("aria-activedescendant");
  });
}

//show the options that have every typed word in their name. The highlighted one, which Enter picks,
//starts with the typed text if any does: "gold egg" is not Gifted Gold Egg
function filterDropdown(search) {
  const selectArea = search.closest(".select-area");
  const menu = selectArea.nextElementSibling.firstElementChild;
  const letters = (text) => text.toLowerCase().replace(/[^a-z0-9 ]/g, " ");
  const words = letters(search.value).split(" ").filter(Boolean);
  const options = Array.from(menu.children);
  const name = (option) => letters(option.textContent).replaceAll(" ", "");
  options.forEach((x) => {
    x.style.display = words.every((word) => name(x).includes(word)) ? "" : "none";
  });
  const shown = options.filter((x) => x.style.display !== "none");
  menu.classList.toggle("no-matches", !shown.length);
  search.removeAttribute("aria-activedescendant");
  highlightDropdownOption(selectArea, options, words.length ? shown.find((x) => name(x).startsWith(words.join(""))) || shown[0] : null);
}

function highlightDropdownOption(selectArea, options, option) {
  options.forEach((x) => x.classList.toggle("hovered", x === option));
  if (!option) return;
  Array.from(option.parentElement.children).forEach((x, i) => {
    x.id = `${selectArea.parentElement.id}-option-${i}`;
    x.setAttribute("aria-selected", x.classList.contains("selected"));
  });
  (selectArea.querySelector(".dropdown-search") || selectArea).setAttribute("aria-activedescendant", option.id);
  option.scrollIntoView({ block: "nearest" });
}

//arrows, Enter and Space work as they do in a native select
function dropdownKeydown(event) {
  const selectArea = event.target.closest?.(".select-area");
  if (!selectArea || keybindRecording || event.ctrlKey || event.metaKey || event.altKey) return;
  const menu = selectArea.nextElementSibling.firstElementChild;
  const open = dropdownOpen === menu;
  const visibleOptions = () => Array.from(menu.querySelectorAll(".option")).filter((x) => x.style.display !== "none");
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (event.key === " " && event.target.matches(".dropdown-search")) return;

  if (event.key === "Tab" || event.key === "Escape") {
    if (!open) return;
    if (event.key === "Escape") event.preventDefault();
    closeAllDropdowns();
    dropdownOpen = false;
  } else if (step || event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    if (!open) {
      selectArea.click();
      const options = visibleOptions();
      highlightDropdownOption(selectArea, options, options.find((x) => x.classList.contains("selected")) || options[0]);
      return;
    }
    const options = visibleOptions();
    const current = options.findIndex((x) => x.classList.contains("hovered"));
    if (step) {
      const next = current < 0 ? 0 : Math.min(options.length - 1, Math.max(0, current + step));
      highlightDropdownOption(selectArea, options, options[next]);
    } else {
      (options[current] || selectArea).click();
    }
  }
}

//a dropdown built without a label is named after the text in front of it
function nameDropdown(event) {
  const selectArea = event.target.closest?.(".select-area");
  if (!selectArea || selectArea.hasAttribute("aria-label")) return;
  const dropdown = selectArea.parentElement;
  const label = dropdown.closest("form")?.querySelector("label") || dropdown.previousElementSibling;
  if (label?.textContent.trim()) selectArea.setAttribute("aria-label", label.textContent.trim());
}
function dropdownHover(event) {
  const option = event.target.closest?.(".option");
  if (option) {
    const optionsEle = option.parentElement;
    Array.from(optionsEle.children).forEach((x) => {
      x.classList.remove("hovered");
    });
    option.classList.add("hovered");
  }
}

function dropdownHoverLeave(event) {
  const option = event.target.closest?.(".option");
  if (option) {
    option.classList.remove("hovered");
  }
}
document.addEventListener("click", dropdownClicked);
document.addEventListener("input", (event) => {
  if (event.target.matches?.(".dropdown-search")) filterDropdown(event.target);
});
document.addEventListener("keydown", dropdownKeydown);
document.addEventListener("keydown", choiceKeydown);
document.addEventListener("focusin", nameDropdown);
document.addEventListener("mouseover", dropdownHover);
document.addEventListener("mouseout", dropdownHoverLeave);

let keybindRecording = false;
// clear a flag left on if the page reloaded mid-recording
if (window.eel) eel.setKeybindRecording(false);
let currentKeybindElement = null;
let keybindSequence = [];

function startKeybindRecording(elementId) {
  const element = document.getElementById(elementId);
  if (keybindRecording) {
    stopKeybindRecording();
    return;
  }

  keybindRecording = true;
  currentKeybindElement = element;
  if (window.eel) eel.setKeybindRecording(true);
  element.style.borderColor = "var(--primary)";
  element.style.boxShadow = "0 0 10px rgba(var(--primary-rgb), 0.3)";
  element.querySelector(".keybind-display").textContent =
    "Press key combination... (Backspace/Delete to clear)";

  keybindSequence = [];

  document.addEventListener("keydown", handleKeybindKeyDown);
  document.addEventListener("keyup", handleKeybindKeyUp);

  // Add click listener to stop recording if user clicks elsewhere
  setTimeout(() => {
    document.addEventListener("click", handleKeybindClickOutside);
  }, 100);
}

function handleKeybindClickOutside(event) {
  if (
    keybindRecording &&
    currentKeybindElement &&
    !currentKeybindElement.contains(event.target)
  ) {
    stopKeybindRecording();
  }
}

// Function to update all keybind displays in real time
async function updateKeybindDisplay() {
  // Update start button text using the existing function from home.js
  if (typeof updateStartButtonText === "function") {
    await updateStartButtonText();
  }

  const settings = await loadAllSettings();
  const defaults = { start_keybind: "F1", pause_keybind: "F2", stop_keybind: "F3", hotbar_buff_start_keybind: "F4" };
  for (const id of keybindIds) {
    const display = document.getElementById(id)?.querySelector(".keybind-display");
    if (!display) continue;
    const key = settings[id] ?? defaults[id] ?? "";
    display.textContent = key ? keybindDisplayText(key) : "Click to record";
  }
  if (typeof refreshToolStopHotkey === "function") await refreshToolStopHotkey();
}

function stopKeybindRecording() {
  if (!keybindRecording) return;

  keybindRecording = false;
  if (window.eel) eel.setKeybindRecording(false);
  if (currentKeybindElement) {
    currentKeybindElement.style.borderColor = "";
    currentKeybindElement.style.boxShadow = "";
    const saved = currentKeybindElement.dataset.keybind;
    currentKeybindElement.querySelector(".keybind-display").textContent = saved
      ? keybindDisplayText(saved)
      : "Click to record";
  }
  currentKeybindElement = null;
  keybindSequence = [];

  document.removeEventListener("keydown", handleKeybindKeyDown);
  document.removeEventListener("keyup", handleKeybindKeyUp);
  document.removeEventListener("click", handleKeybindClickOutside);
}

function handleKeybindKeyDown(event) {
  if (!keybindRecording || !currentKeybindElement) return;

  event.preventDefault();
  event.stopPropagation();

  const keyName = keybindKeyFromEvent(event);
  if (!keyName || keyName === "Fn") return;

  if (keyName === "Backspace" || keyName === "Delete") {
    const element = currentKeybindElement;
    stopKeybindRecording();
    saveKeybind(element, "");
    return;
  }

  if (!keybindSequence.includes(keyName)) {
    keybindSequence.push(keyName);
  }

  const displayText = sortKeybindKeys(keybindSequence).join(" + ");
  currentKeybindElement.querySelector(".keybind-display").textContent =
    displayText;
}

async function finalizeKeybind() {
  if (!keybindRecording || !currentKeybindElement) return;

  const element = currentKeybindElement;
  const keybindString = sortKeybindKeys(keybindSequence).join("+");
  const error = keybindValidationError(keybindString, element.id);
  // Stop first so releasing the remaining modifier keys cannot save twice.
  stopKeybindRecording();
  if (error) {
    alert(error);
  } else {
    await saveKeybind(element, keybindString);
  }
}

function handleKeybindKeyUp(event) {
  if (!keybindRecording || !currentKeybindElement) return;

  event.preventDefault();
  event.stopPropagation();

  // Finalize the keybind when any key is released
  finalizeKeybind();
}

/*
=============================================
Image Zoom Functionality
=============================================
*/

let zoomLevel = 1;
let zoomModal = null;
let zoomedImage = null;
let imageContainer = null;
let translateX = 0;
let translateY = 0;

function initializeImageZoom() {
  zoomModal = document.createElement("div");
  zoomModal.id = "zoom-modal";
  zoomModal.style.cssText = `
    display: none;
    position: fixed;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background-color: rgba(0, 0, 0, 0.9);
    z-index: 10000;
    cursor: zoom-out;
    overflow: hidden;
  `;

  imageContainer = document.createElement("div");
  imageContainer.id = "zoom-image-container";
  imageContainer.style.cssText = `
    display: flex;
    justify-content: center;
    align-items: center;
    width: 100%;
    height: 100%;
    position: relative;
    overflow: hidden;
  `;

  zoomedImage = document.createElement("img");
  zoomedImage.id = "zoomed-image";
  zoomedImage.style.cssText = `
    max-width: 90vw;
    max-height: 90vh;
    transition: transform 0.1s ease;
    cursor: zoom-in;
    transform-origin: center center;
  `;

  const controlsContainer = document.createElement("div");
  controlsContainer.style.cssText = `
    position: fixed;
    top: 2rem;
    right: 2rem;
    display: flex;
    gap: 1rem;
    z-index: 10001;
  `;

  const zoomInBtn = document.createElement("button");
  zoomInBtn.textContent = "+";
  zoomInBtn.className = "zoom-control-btn";
  zoomInBtn.onclick = (e) => {
    e.stopPropagation();
    zoomImageCentered(1.2);
  };

  const zoomOutBtn = document.createElement("button");
  zoomOutBtn.textContent = "-";
  zoomOutBtn.className = "zoom-control-btn";
  zoomOutBtn.onclick = (e) => {
    e.stopPropagation();
    zoomImageCentered(0.8);
  };

  const resetBtn = document.createElement("button");
  resetBtn.textContent = "Reset";
  resetBtn.className = "zoom-control-btn";
  resetBtn.onclick = (e) => {
    e.stopPropagation();
    resetZoom();
  };

  const closeBtn = document.createElement("button");
  closeBtn.textContent = "×";
  closeBtn.className = "zoom-control-btn";
  closeBtn.style.fontSize = "2rem";
  closeBtn.onclick = (e) => {
    e.stopPropagation();
    closeZoomModal();
  };

  controlsContainer.appendChild(zoomInBtn);
  controlsContainer.appendChild(zoomOutBtn);
  controlsContainer.appendChild(resetBtn);
  controlsContainer.appendChild(closeBtn);

  imageContainer.appendChild(zoomedImage);
  zoomModal.appendChild(imageContainer);
  zoomModal.appendChild(controlsContainer);

  // Scroll wheel zoom (mouse position based)
  imageContainer.addEventListener("wheel", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const delta = e.deltaY > 0 ? 0.9 : 1.1;
    zoomImageAtMouse(delta, e.clientX, e.clientY);
  });

  zoomModal.onclick = (e) => {
    if (e.target === zoomModal || e.target === imageContainer) {
      closeZoomModal();
    }
  };

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && zoomModal.style.display === "block") {
      closeZoomModal();
    }
  });

  document.body.appendChild(zoomModal);

  document.addEventListener("click", (e) => {
    if (e.target.classList.contains("zoomable-image")) {
      e.preventDefault();
      e.stopPropagation();
      openZoomModal(e.target.src);
    }
  });
}

function openZoomModal(imageSrc) {
  zoomedImage.src = imageSrc;
  resetZoom();
  zoomModal.style.display = "block";
  document.body.style.overflow = "hidden";
}

function closeZoomModal() {
  zoomModal.style.display = "none";
  document.body.style.overflow = "";
}

function zoomImageAtMouse(factor, clientX, clientY) {
  const rect = imageContainer.getBoundingClientRect();
  const containerCenterX = rect.left + rect.width / 2;
  const containerCenterY = rect.top + rect.height / 2;

  // Get mouse position relative to container center
  const mouseOffsetX = clientX - containerCenterX;
  const mouseOffsetY = clientY - containerCenterY;

  const newZoomLevel = zoomLevel * factor;
  const clampedZoom = Math.max(0.5, Math.min(newZoomLevel, 5));

  if (clampedZoom === zoomLevel) return; // No change if at limits

  // Calculate the zoom point relative to the image center
  // We need to adjust translate to keep the point under the mouse fixed
  const zoomRatio = clampedZoom / zoomLevel;

  // Adjust translate to zoom towards mouse position
  translateX = translateX * zoomRatio - mouseOffsetX * (zoomRatio - 1);
  translateY = translateY * zoomRatio - mouseOffsetY * (zoomRatio - 1);

  zoomLevel = clampedZoom;
  updateImageTransform();
}

function zoomImageCentered(factor) {
  const newZoomLevel = zoomLevel * factor;
  zoomLevel = Math.max(0.5, Math.min(newZoomLevel, 5));

  // For centered zoom, reset translate
  translateX = 0;
  translateY = 0;
  updateImageTransform();
}

function updateImageTransform() {
  zoomedImage.style.transform = `translate(${translateX}px, ${translateY}px) scale(${zoomLevel})`;
}

function resetZoom() {
  zoomLevel = 1;
  translateX = 0;
  translateY = 0;
  updateImageTransform();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initializeImageZoom);
} else {
  initializeImageZoom();
}

