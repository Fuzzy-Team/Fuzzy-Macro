/*
=============================================
Home Tab
=============================================
*/

//show the start/stop button for a run state (0 = stopping, 1 = starting, 2 = running, 3 = stopped, 4 = reconnecting, 6 = paused)
function renderRunButtons(runState, settings) {
  const startKey = settings.start_keybind || "F1";
  const pauseKey = settings.pause_keybind || "F2";
  const stopKey = settings.stop_keybind || "F3";
  const startBtn = document.getElementById("start-btn");
  const stopBtn = document.getElementById("stop-btn");

  if (runState === 2) {
    // Running: show Stop button
    if (startBtn) startBtn.classList.add("d-none");
    if (stopBtn) {
      stopBtn.classList.remove("d-none");
      stopBtn.disabled = false;
      stopBtn.textContent = `Stop [${stopKey}]`;
    }
  } else if (runState === 0) {
    // Stopping: keep controls disabled until backend cleanup finishes
    if (startBtn) startBtn.classList.add("d-none");
    if (stopBtn) {
      stopBtn.classList.remove("d-none");
      stopBtn.disabled = true;
      stopBtn.textContent = "Stopping...";
    }
  } else if (runState === 1) {
    // Start requested: the backend is still opening Roblox and setting up, so
    // keep Start hidden and Stop available instead of reverting to Start.
    if (startBtn) startBtn.classList.add("d-none");
    if (stopBtn) {
      stopBtn.classList.remove("d-none");
      stopBtn.disabled = false;
      stopBtn.textContent = `Starting... Stop [${stopKey}]`;
    }
  } else if (runState === 4) {
    // Reconnecting: the supervisor still owns the session, so Start must stay
    // hidden and Stop must remain available until the macro is running again.
    if (startBtn) startBtn.classList.add("d-none");
    if (stopBtn) {
      stopBtn.classList.remove("d-none");
      stopBtn.disabled = false;
      stopBtn.textContent = `Reconnecting... Stop [${stopKey}]`;
    }
  } else if (runState === 6) {
    // Paused: show Unpause button
    if (startBtn) {
      startBtn.classList.remove("d-none");
      startBtn.classList.remove("active");
      startBtn.disabled = false;
      startBtn.textContent = `Unpause [${pauseKey}]`;
    }
    if (stopBtn) stopBtn.classList.add("d-none");
  } else {
    // Stopped: show Start button only
    if (startBtn) {
      startBtn.classList.remove("d-none");
      startBtn.classList.remove("active");
      startBtn.disabled = false;
      startBtn.textContent = `Start [${startKey}]`;
    }
    if (stopBtn) stopBtn.classList.add("d-none");
  }
}

//update the button text with current keybinds and state
async function updateStartButtonText(settings = null) {
  const currentSettings = settings || await loadAllSettings();
  try {
    renderRunButtons(await eel.getRunState()(), currentSettings);
  } catch (error) {
    renderRunButtons(3, currentSettings); // run state unknown: show the start button
  }
}

//toggle the start/stop/pause button visuals based on run state
eel.expose(toggleStartStop);
async function toggleStartStop() {
  const settings = await loadAllSettings();
  try {
    renderRunButtons(await eel.getRunState()(), settings);
    return true;
  } catch (error) {
    return false;
  }
}

// Match the backend's 100-entry history (app.py) so the log DOM cannot grow all session.
const MAX_LOG_ENTRIES = 100;

const DOCS_LINK = /https:\/\/www\.fuzzymacro\.com\/docs\/([a-z0-9/-]+)/;

function createLogEntry(time = "", msg = "", color = "") {
  let timeText = "";
  if (time) timeText = `[${time}]`;

  const logEntry = document.createElement("div");
  logEntry.className = "log-msg";
  logEntry.innerHTML = `<span style="background-color: #${color}; align-self: start"></span>`;
  // Python joins title and description with <br>; everything else is plain text.
  logEntry.append(`${timeText} `);
  msg.split("<br>").forEach((part, i) => {
    if (i) logEntry.append(document.createElement("br"));
    // Only our own docs links become buttons; the rest stays plain text.
    part.split(DOCS_LINK).forEach((piece, index) => {
      if (index % 2 === 0) return logEntry.append(piece);
      const link = document.createElement("button");
      link.type = "button";
      link.className = "log-docs-link";
      link.dataset.docs = piece;
      link.textContent = `fuzzymacro.com/docs/${piece}`;
      logEntry.append(link);
    });
  });
  return logEntry;
}

function appendLogs(entries) {
  const logs = document.getElementById("logs");
  if (!logs || !Array.isArray(entries) || entries.length === 0) return;

  const slice = entries.slice(-MAX_LOG_ENTRIES);
  const fragment = document.createDocumentFragment();
  const appended = slice.map((entry) => {
    const node = createLogEntry(entry.time, entry.msg, entry.color);
    fragment.appendChild(node);
    return node;
  });
  logs.appendChild(fragment);
  while (logs.childElementCount > MAX_LOG_ENTRIES) {
    logs.firstElementChild.remove();
  }

  filterLogs();
  if (appended.some((node) => !node.hidden)) logs.scrollTop = logs.scrollHeight;
}

eel.expose(log);
function log(time = "", msg = "", color = "") {
  appendLogs([{ time, msg, color }]);
}

function getLogSearchTerms() {
  const input = document.getElementById("log-search-input");
  return (input?.value || "")
    .toLocaleLowerCase()
    .trim()
    .split(/\s+/)
    .filter(Boolean);
}

function filterLogs() {
  const logs = document.getElementById("logs");
  if (!logs) return;

  const terms = getLogSearchTerms();
  const entries = Array.from(logs.querySelectorAll(".log-msg"));
  let matchCount = 0;

  entries.forEach((entry) => {
    const text = entry.textContent.toLocaleLowerCase();
    const matches = terms.every((term) => text.includes(term));
    entry.hidden = !matches;
    if (matches) matchCount += 1;
  });

  const status = document.getElementById("log-search-status");
  if (status) {
    status.textContent = terms.length ? `${matchCount} of ${entries.length}` : "";
  }
}

//returns a html string for the task
//taskId: its id in the task priority order; rows without one can't be moved or disabled
//entry: which gather list entry the row is, when a field can have several
function taskHTML(title, desc = "", taskId = "", entry = "") {
  const name = escapeHtml(toTitleCase(taskId.replace(/^(gather|collect|kill|quest|badge)_/, "").replaceAll("_", " ")));
  const controls = `
        <div class="home-task-controls">
            <span class="home-task-grip" role="button" tabindex="0" title="Drag to reorder" aria-label="Move ${name}. Use the up and down arrow keys.">⋮⋮</span>
            <button type="button" class="home-task-remove" title="Disable ${name}" aria-label="Disable ${name}">&times;</button>
        </div>`;
  const html = `
    <div class="home-task"${taskId ? ` data-task-id="${escapeHtml(taskId)}" data-entry="${entry}" draggable="true"` : ""}>
        <div style="font-size: 1.1rem;">${title}</div>
        <div style="font-size: 0.9rem; color: #ADB5BD; display:flex; align-items:center;">${desc.includes("<img") ? desc : toTitleCase(desc)
    }</div>
        <div style="background-color: #949393; height: 1px; width: 95%; margin-top: 0.4rem;"></div>${taskId ? controls : ""}
    </div>
    `;
  return html;
}

function secondsToMinsAndHours(time) {
  if (time < 0) return "Ready!";
  const hours = Math.floor(time / 3600);
  const minutes = Math.floor((time - hours * 3600) / 60);
  return `${hours}h ${minutes}m`;
}

eel.expose(loadTasks);
// Prevent updates while user is actively changing the dropdown
let isUserChangingMode = false;
let modeUpdateTimeout = null;

eel.expose(updateMacroMode);
async function updateMacroMode() {
  if (isUserChangingMode) {
    return;
  }

  if (modeUpdateTimeout) {
    clearTimeout(modeUpdateTimeout);
  }

  // Debounce updates to prevent flashing
  modeUpdateTimeout = setTimeout(async () => {
    const settings = await loadAllSettings();
    const macroModeDropdown = document.getElementById("macro_mode");
    if (macroModeDropdown && !isUserChangingMode) {
      const currentValue = settings.macro_mode || "normal";

      // Only update if the value actually differs to prevent unnecessary DOM updates
      if (macroModeDropdown.value !== currentValue) {
        macroModeDropdown.value = currentValue;
        refreshVicHopStats();
      }
    }
  }, 50);
}

let lastTaskListEl = null;
let lastTaskListOut = null;
let loadTasksInFlight = null;
let loadTasksPending = false;

function setTaskListHTML(html) {
  const taskList = document.getElementById("task-list");
  if (!taskList) return;
  // A drag or an unsaved edit is ahead of the settings; the list reloads once it finishes.
  if (taskListEdits || taskList.querySelector(".home-task.dragging")) return;
  if (taskList === lastTaskListEl && html === lastTaskListOut) return;
  const focused = taskList.contains(document.activeElement) ? document.activeElement : null;
  const focusedRow = focused?.closest(".home-task");
  taskList.innerHTML = html;
  lastTaskListEl = taskList;
  lastTaskListOut = html;
  if (focusedRow) {
    homeTaskRows()
      .find((row) => row.dataset.taskId === focusedRow.dataset.taskId && row.dataset.entry === focusedRow.dataset.entry)
      ?.querySelector(`.${focused.className}`)
      ?.focus({ preventScroll: true });
  }
}

let taskListEdits = 0;
let taskListEditQueue = Promise.resolve();

function homeTaskRows() {
  return Array.from(document.querySelectorAll("#task-list .home-task[data-task-id]"));
}

// Edits run one at a time, so quick clicks can't overwrite each other's saved list.
function editTaskList(edit) {
  taskListEdits += 1;
  taskListEditQueue = taskListEditQueue.then(async () => {
    try {
      await edit(await loadAllSettings());
    } catch (error) {
      console.error("Could not update the task list:", error);
    } finally {
      taskListEdits -= 1;
    }
    if (!taskListEdits) await reloadEditedTaskList();
  }).catch((error) => console.error("Could not reload the task list:", error));
  return taskListEditQueue;
}

// The rows were changed by hand, so draw them again even if the settings match the last draw.
async function reloadEditedTaskList() {
  lastTaskListOut = null;
  await loadTasks();
}

// Put a task directly above the enabled task now below it (or below the last one).
// Tasks that aren't on Home keep their places.
function moveTaskInOrder(order, taskId, homeIds) {
  const rest = order.filter((id) => id !== taskId);
  const position = homeIds.indexOf(taskId);
  const next = homeIds.slice(position + 1).find((id) => rest.includes(id));
  const previous = homeIds.slice(0, position).reverse().find((id) => rest.includes(id));
  let index = rest.length;
  if (next) index = rest.indexOf(next);
  else if (previous) index = rest.lastIndexOf(previous) + 1;
  rest.splice(index, 0, taskId);
  return rest;
}

function saveHomeTaskMove(taskId) {
  const homeIds = [...new Set(homeTaskRows().map((row) => row.dataset.taskId))];
  return editTaskList(async (settings) => {
    const saved = settings.task_priority_order || [];
    const order = moveTaskInOrder(saved, taskId, homeIds);
    if (order.join() === saved.join()) return;
    if (!(await saveSettingValue("profile", "task_priority_order", order))) return;
    // The Task Priority list saves the rows it shows, so it must match.
    const priorityList = document.getElementById("task_priority_order");
    if (priorityList) loadDragListOrder(priorityList, order, settings);
  });
}

// Turn a task off the same way its own tab does.
function disableHomeTask(taskId, entry) {
  return editTaskList(async (settings) => {
    let id = {
      collect_sprouts: "sprouts_enable",
      collect_sticker_sprout: "sticker_sprout_watch",
      blender: "blender_enable",
      planters: "planters_mode",
      auto_field_boost: "Auto_Field_Boost",
    }[taskId];
    let value = taskId === "planters" ? 0 : false;
    if (taskId.startsWith("gather_")) {
      const field = taskId.replace("gather_", "").replace("_", " ");
      id = "fields_enabled";
      value = settings.fields_enabled.map(
        (enabled, i) => enabled && !(settings.fields[i] === field && (entry === "" || Number(entry) === i))
      );
    } else if (/^(quest|badge)_/.test(taskId)) {
      const [type] = taskId.split("_");
      id = `${taskId.slice(type.length + 1)}_${type}`;
    } else if (!id) {
      id = taskId.replace(/^(collect|kill)_/, "");
    }
    if (!(await saveSettingValue("profile", id, value))) return;

    // The other tabs load once, so update the inputs they already show.
    if (id === "fields_enabled") {
      const fieldEnable = document.getElementById("field_enable");
      if (fieldEnable) fieldEnable.checked = Boolean(value[fieldNo - 1]);
    } else {
      loadInputs({ [id]: value });
      if (id === "planters_mode" && document.getElementById(id)) changePlanterMode(false);
    }
    refreshPriorityHighlights({ ...settings, [id]: value });
  });
}

async function loadTasks() {
  if (!document.getElementById("task-list")) return;
  if (loadTasksInFlight) {
    loadTasksPending = true;
    return loadTasksInFlight;
  }
  loadTasksInFlight = (async () => {
    try {
      do {
        loadTasksPending = false;
        try {
          const settings = await loadAllSettings();
          if (!loadTasksPending) await renderTasksOnce(settings);
        } catch (error) {
          // A profile switch can queue a new load while the old one fails.
          if (!loadTasksPending) throw error;
        }
      } while (loadTasksPending);
    } finally {
      loadTasksInFlight = null;
    }
  })();
  return loadTasksInFlight;
}

async function renderTasksOnce(setdat) {
  if (!document.getElementById("task-list")) return;
  let out = "";
  const planterTimerContainer = document.getElementById("planter-timers-container");
  const plantersVisible = (setdat.macro_mode || "normal") === "normal" && Number(setdat["planters_mode"]) > 0;
  if (planterTimerContainer && !plantersVisible) planterTimerContainer.classList.remove("show");

  // Update macro mode dropdown to match current settings (only if user is not actively changing it)
  const macroModeDropdown = document.getElementById("macro_mode");
  if (macroModeDropdown && !isUserChangingMode) {
    const currentValue = setdat.macro_mode || "normal";

    if (macroModeDropdown.value !== currentValue) {
      macroModeDropdown.value = currentValue;
    }
  }

  syncHomePanels();

  if (setdat.macro_mode === "alt") {
    out += taskHTML("Alt Mode", "Gathers the host-assigned field indefinitely");
    out += taskHTML("Host Controlled", "The host assigns the field before every Alt Mode run");
    setTaskListHTML(out);
    return;
  }

  // Check if field-only mode is enabled
  if (setdat.macro_mode === "field") {
    out += taskHTML("Field Only Mode", "🌾 Gathering in fields only");

    // Get priority order and filter to only include gather tasks for enabled fields
    const priorityOrder = setdat.task_priority_order || [];
    const fieldOnlyTasks = [];

    for (const taskId of priorityOrder) {
      if (taskId.startsWith("gather_")) {
        const fieldName = taskId.replace("gather_", "").replace("_", " ");
        for (let i = 0; i < setdat.fields_enabled.length; i++) {
          if (setdat.fields_enabled[i] && setdat.fields[i] === fieldName) {
            fieldOnlyTasks.push(taskId);
            break;
          }
        }
      }
    }

    // If no gather tasks are in priority order, fall back to sequential order of enabled fields
    if (fieldOnlyTasks.length === 0) {
      for (let i = 0; i < setdat.fields_enabled.length; i++) {
        if (setdat.fields_enabled[i]) {
          const field = setdat.fields[i];
          fieldOnlyTasks.push(`gather_${field.replaceAll(" ", "_")}`);
        }
      }
    }

    // Display gather tasks in priority order
    let gatherIndex = 1;
    for (const taskId of fieldOnlyTasks) {
      const fieldName = taskId.replace("gather_", "").replace("_", " ");
      out += taskHTML(
        `Gather ${gatherIndex}`,
        `${fieldEmojis[fieldName.replaceAll(" ", "_")]} ${escapeHtml(fieldName)}`,
        taskId
      );
      gatherIndex++;
    }

    setTaskListHTML(out);
    return;
  }

  // Check if quest mode is enabled
  if (setdat.macro_mode === "quest") {
    out += taskHTML("Quest Mode", "📜 Doing quests only");

    // Add quest tasks that are enabled
    const questTasks = [
      { key: "honey_bee_quest", name: "Honey Bee Quest", emoji: "🐝" },
      { key: "bucko_bee_quest", name: "Bucko Bee Quest", emoji: "🏴‍☠️" },
      { key: "riley_bee_quest", name: "Riley Bee Quest", emoji: "🎸" },
      { key: "panda_bear_quest", name: "Panda Bear Quest", emoji: "🐻" },
      { key: "science_bear_quest", name: "Science Bear Quest", emoji: "🐻" },
      { key: "mother_bear_quest", name: "Mother Bear Quest", emoji: "🐻" },
      { key: "onett_quest", name: "Onett Quest", emoji: "🐻" },
      { key: "spirit_bear_quest", name: "Spirit Bear Quest", emoji: "🐻" },
      { key: "polar_bear_quest", name: "Polar Bear Quest", emoji: "🐻" },
      { key: "brown_bear_quest", name: "Brown Bear Quest", emoji: "🐻" },
      { key: "black_bear_quest", name: "Black Bear Quest", emoji: "🐻" },
    ];

    // Quest givers run in priority order
    const questOrder = setdat.task_priority_order || [];
    for (const quest of questTasks) {
      quest.id = `quest_${quest.key.replace("_quest", "")}`;
      const position = questOrder.indexOf(quest.id);
      quest.position = position < 0 ? questOrder.length : position;
    }
    questTasks.sort((a, b) => a.position - b.position);

    for (const quest of questTasks) {
      if (setdat[quest.key]) {
        out += taskHTML(quest.name, `${quest.emoji} ${quest.name}`, quest.id);
      }
    }

    setTaskListHTML(out);
    return;
  }

  // Show the dedicated server-hopping mode.
  if (setdat.macro_mode === "vic") {
    out += taskHTML("Vic Hop Mode", "Search public servers for night and hunt Vicious Bee");
    setTaskListHTML(out);
    return;
  }

  if (setdat.macro_mode === "bug") {
    out += taskHTML("Bug Run Mode", "🐞 Doing bug runs only (including bosses)");

    // Get priority order and filter to only include enabled kill tasks
    const priorityOrder = setdat.task_priority_order || [];
    const bugOnlyTasks = [];

    for (const taskId of priorityOrder) {
      if (taskId === "ant_challenge") {
        if (setdat["ant_challenge"]) bugOnlyTasks.push(taskId);
      } else if (taskId === "stinger_hunt") {
        if (setdat["stinger_hunt"]) bugOnlyTasks.push(taskId);
      } else if (taskId.startsWith("kill_")) {
        const mob = taskId.replace("kill_", "");
        if (setdat[mob]) {
          bugOnlyTasks.push(taskId);
        }
      }
    }

    for (const taskId of bugOnlyTasks) {
      if (taskId === "ant_challenge") {
        const emoji = killEmojis["ant_challenge"] || "";
        out += taskHTML("Collect", `${emoji} Ant Challenge`, taskId);
      } else if (taskId === "stinger_hunt") {
        const emoji = killEmojis["stinger_hunt"] || "";
        out += taskHTML("Kill", `${emoji} Stinger Hunt`, taskId);
      } else {
        const mob = taskId.replace("kill_", "");
        const displayName = mob === "rhinobeetle" ? "rhino beetle" : mob;
        const emoji = killEmojis[mob] || "";
        out += taskHTML("Kill", `${emoji} ${toTitleCase(displayName.replaceAll("_", " ") )}`, taskId);
      }
    }

    setTaskListHTML(out);
    return;
  }

  // Boost and Resources modes show only their own task types (same rule as the macro loop)
  const boosters = ["collect_blue_booster", "collect_red_booster", "collect_mountain_booster"];
  const modeRunsTask = {
    boost: (id) => id.startsWith("gather_") || id === "auto_field_boost" || boosters.includes(id),
    resources: (id) =>
      id.startsWith("kill_") || id.startsWith("collect_") || ["ant_challenge", "stinger_hunt", "mondo_buff"].includes(id),
  }[setdat.macro_mode];
  if (setdat.macro_mode === "boost") {
    out += taskHTML("Boost Mode", "🚀 Boosters, boost buffs and gathering only");
  } else if (setdat.macro_mode === "resources") {
    out += taskHTML("Resources Mode", "📦 Kills and collects only");
  }

  // Get priority order from settings, or use default order if not set
  const priorityOrder = (setdat.task_priority_order || []).filter((id) => !modeRunsTask || modeRunsTask(id));

  // Helper function to check if a task is enabled and get its display info
  function getTaskDisplayInfo(taskId) {
    if (taskId.startsWith("gather_")) {
      const fieldName = taskId.replace("gather_", "").replace("_", " ");
      for (let i = 0; i < setdat.fields_enabled.length; i++) {
        if (setdat.fields_enabled[i] && setdat.fields[i] === fieldName) {
          const emoji = fieldEmojis[fieldName.replaceAll(" ", "_")] || "";
          return {
            enabled: true,
            title: `Gather ${i + 1}`,
            desc: `${emoji} ${escapeHtml(fieldName)}`,
          };
        }
      }
      return { enabled: false };
    }

    if (taskId.startsWith("collect_") && !boosters.includes(taskId)) {
      const collectName = taskId.replace("collect_", "");

      // Handle special cases
      if (collectName === "sticker_printer") {
        if (!setdat.sticker_printer) return { enabled: false };
        return {
          enabled: true,
          title: "Collect",
          desc: `${collectEmojis.sticker_printer || ""} ${toTitleCase(
            "sticker printer"
          )}`,
        };
      }

      if (collectName === "sticker_stack") {
        if (!setdat.sticker_stack) return { enabled: false };
        return {
          enabled: true,
          title: "Boost",
          desc: toImgArray(stickerStackIcon).join("<br>"),
        };
      }

      if (collectName === "sprouts") {
        if (!setdat.sprouts_enable) return { enabled: false };
        return {
          enabled: true,
          title: "Collect",
          desc: `🌱 Sprouts`,
        };
      }

      if (collectName === "sticker_sprout") {
        if (!setdat.sticker_sprout_watch) return { enabled: false };
        return {
          enabled: true,
          title: "Collect",
          desc: `🌱 Sticker Sprout`,
        };
      }

      // Regular collect items
      if (!setdat[collectName]) return { enabled: false };
      const emoji = collectEmojis[collectName] || "";
      return {
        enabled: true,
        title: "Collect",
        desc: `${emoji} ${toTitleCase(collectName.replaceAll("_", " "))}`,
      };
    }

    if (taskId.startsWith("kill_")) {
      const mob = taskId.replace("kill_", "");
      // Check if this mob is enabled
      if (!setdat[mob]) return { enabled: false };
      const displayName = mob === "rhinobeetle" ? "rhino beetle" : mob;
      const emoji = killEmojis[mob] || "";
      return {
        enabled: true,
        title: "Kill",
        desc: `${emoji} ${toTitleCase(displayName.replaceAll("_", " "))}`,
      };
    }

    if (taskId.startsWith("quest_")) {
      const questName = taskId.replace("quest_", "");
      const questKey = `${questName}_quest`;
      if (!setdat[questKey]) return { enabled: false };
      const emoji = questGiverEmojis[questKey] || "";
      return {
        enabled: true,
        title: "Quest",
        desc: `${emoji} ${toTitleCase(questName.replaceAll("_", " "))}`,
      };
    }

    if (taskId.startsWith("badge_")) {
      const badgeName = taskId.replace("badge_", "");
      if (!setdat[`${badgeName}_badge`]) return { enabled: false };
      return {
        enabled: true,
        title: "Badge",
        desc: `🏅 ${toTitleCase(badgeName.replaceAll("_", " "))}`,
      };
    }

    // Special tasks
    if (taskId === "blender") {
      if (!setdat.blender_enable) return { enabled: false };
      const selectedBlenderItems = {};
      const blenderItemSlots = setdat.blender_slots;
      for (let i = 1; i <= blenderItemSlots; i++) {
        const item = setdat[`blender_item_${i}`]?.replaceAll(" ", "_");
        if (item == "none" || !item) continue;
        selectedBlenderItems[toTitleCase(item.replaceAll("_", " "))] =
          blenderIcons[item];
      }
      return {
        enabled: true,
        title: "Blender",
        desc: toImgArray(selectedBlenderItems).join("<br>"),
      };
    }

    if (taskId === "planters") {
      if (!setdat.planters_mode) return { enabled: false };
      const type = setdat.planters_mode == 1 ? "Manual" : "Auto";
      return {
        enabled: true,
        title: "Planters",
        desc: type,
      };
    }

    if (taskId === "mondo_buff") {
      if (!setdat.mondo_buff) return { enabled: false };
      return {
        enabled: true,
        title: "Kill",
        desc: `${collectEmojis.mondo_buff || ""} ${toTitleCase("mondo")}`,
      };
    }

    if (taskId === "stinger_hunt") {
      if (!setdat.stinger_hunt) return { enabled: false };
      return {
        enabled: true,
        title: "Kill",
        desc: `${killEmojis.stinger_hunt || ""} ${toTitleCase("stinger hunt")}`,
      };
    }

    if (taskId === "auto_field_boost") {
      if (!setdat.Auto_Field_Boost) return { enabled: false };
      return {
        enabled: true,
        title: "Boost",
        desc: `${collectEmojis.Auto_Field_Boost || ""} ${toTitleCase(
          "auto field boost"
        )}`,
      };
    }

    if (taskId === "ant_challenge") {
      if (!setdat.ant_challenge) return { enabled: false };
      return {
        enabled: true,
        title: "Collect",
        desc: `${killEmojis.ant_challenge || ""} ${toTitleCase(
          "ant challenge"
        )}`,
      };
    }

    // Field boosters (blue_booster, red_booster, mountain_booster)
    if (
      taskId === "collect_blue_booster" ||
      taskId === "collect_red_booster" ||
      taskId === "collect_mountain_booster"
    ) {
      const boosterName = taskId.replace("collect_", "");
      if (!setdat[boosterName]) return { enabled: false };
      const emoji = fieldBoosterEmojis[boosterName] || "";
      return {
        enabled: true,
        title: "Boost",
        desc: `${emoji} ${toTitleCase(boosterName.replaceAll("_", " "))}`,
      };
    }

    return { enabled: false };
  }

  // Show all tasks in priority order, but expand gather tasks to show all instances from fields array
  if (priorityOrder && priorityOrder.length > 0) {
    // A saved order can list a task more than once; it is one row here, as in Task Priority.
    for (const taskId of new Set(priorityOrder)) {
      if (taskId.startsWith("gather_")) {
        // For gather tasks, show all instances of that field type from fields array
        const fieldName = taskId.replace("gather_", "").replace("_", " ");
        for (let i = 0; i < setdat.fields.length; i++) {
          if (setdat.fields_enabled[i] && setdat.fields[i] === fieldName) {
            const field = setdat.fields[i];
            out += taskHTML(
              `Gather ${i + 1}`,
              `${fieldEmojis[field.replaceAll(" ", "_")]} ${escapeHtml(field)}`,
              taskId,
              i
            );
          }
        }
      } else {
        // For non-gather tasks, show them normally
        const taskInfo = getTaskDisplayInfo(taskId);
        if (taskInfo.enabled) {
          out += taskHTML(taskInfo.title, taskInfo.desc, taskId);
        }
      }
    }
  } else if (!modeRunsTask) {
    // No saved priority order (and no Boost/Resources filter): list tasks in the old fixed order, gather tasks last
    //load quest givers
    for (const [k, v] of Object.entries(questGiverEmojis)) {
      if (!setdat[k]) continue;
      out += taskHTML(
        "Quest",
        `${v} ${toTitleCase(k.replaceAll("quest", "").replaceAll("_", " "))}`
      );
    }

    //load collect
    for (const [k, v] of Object.entries(collectEmojis)) {
      if (!setdat[k]) continue;
      out += taskHTML("Collect", `${v} ${toTitleCase(k.replaceAll("_", " "))}`);
    }
    //blender
    if (setdat["blender_enable"]) {
      const selectedBlenderItems = {};
      const blenderItemSlots = setdat.blender_slots;
      for (let i = 1; i <= blenderItemSlots; i++) {
        const item = setdat[`blender_item_${i}`]?.replaceAll(" ", "_");
        if (item == "none" || !item) continue;
        selectedBlenderItems[toTitleCase(item.replaceAll("_", " "))] =
          blenderIcons[item];
      }
      out += taskHTML("Blender", toImgArray(selectedBlenderItems).join("<br>"));
    }
    //planters
    if (setdat["planters_mode"]) {
      const type = setdat["planters_mode"] == 1 ? "Manual" : "Auto";
      out += taskHTML("Planters", type);
    }
    //load kill
    for (let [k, v] of Object.entries(killEmojis)) {
      if (!setdat[k]) continue;
      if (k == "rhinobeetle") k = "rhino beetle";
      out += taskHTML("Kill", `${v} ${toTitleCase(k.replaceAll("_", " "))}`);
    }
    //load field boosters
    for (const [k, v] of Object.entries(fieldBoosterEmojis)) {
      if (!setdat[k]) continue;
      out += taskHTML(
        "Collect Buff",
        `${v} ${toTitleCase(k.replaceAll("_", " "))}`
      );
    }
    //load sticker stack
    for (const [k, v] of Object.entries(stickerStackIcon)) {
      if (!setdat[k]) continue;
      out += taskHTML(
        "Collect Buff",
        toImgArray(stickerStackIcon).join("<br>")
      );
    }

    //load gather tasks (enabled fields)
    for (let i = 0; i < setdat.fields_enabled.length; i++) {
      if (setdat.fields_enabled[i]) {
        const field = setdat.fields[i];
        const emoji = fieldEmojis[field.replaceAll(" ", "_")] || "";
        out += taskHTML(`Gather ${i + 1}`, `${emoji} ${escapeHtml(field)}`);
      }
    }
  }

  setTaskListHTML(out);

  //planter timers

  function getPlanterHTML(planter, field, harvestTime, index) {
    const timeRemaining = secondsToMinsAndHours(planterSecondsLeft(harvestTime));
    // Normalize field to fieldNectarIcons key format (lowercase, spaces -> underscores)
    const fieldKey = (field || "").toLowerCase().replace(/\s+/g, "_");
    const nectarIcon = fieldNectarIcons[fieldKey]
      ? `<img src="./assets/icons/${fieldNectarIcons[fieldKey]}.png" class="planter-nectar-overlay">`
      : "";
    return `
            <div class="planter">
                <div class="planter-img-wrap">
                    <img class="planter-img" src="./assets/icons/${planter.replaceAll(
      " ",
      "_"
    )}_planter.png">${nectarIcon}
                </div>
                <div class="field-row">
                    <span>${toTitleCase(field)}</span>
                </div>
                <span data-harvest-time="${Number(harvestTime)}" data-slot="${index}" class="time ${timeRemaining == "Ready!" ? "ready" : ""
      }">${timeRemaining}</span>
                <button class="purple-button reset-planter-btn" data-index="${index}" style="margin-top: 0.5rem; padding: 0.3rem 0.6rem; font-size: 0.75rem;">Reset</button>
            </div> 
        `;
  }

  if (planterTimerContainer && plantersVisible) {
    planterTimerContainer.classList.add("show");
    let planterData;
    const planterContainer =
      planterTimerContainer.querySelector(".planter-timers");
    let planterTimersOut = "";
    planterHeldSeconds = await eel.getPlanterHeldSeconds()();
    const due = await eel.getPlanterDueTimes()();

    if (setdat["planters_mode"] == 1) {
      planterData = await eel.getManualPlanterData()();
      for (let i = 0; i < planterData.planters.length; i++) {
        if (planterData.planters[i]) {
          planterTimersOut += getPlanterHTML(
            planterData.planters[i],
            planterData.fields[i],
            due[i] ?? planterData.harvestTimes[i],
            i
          );
        }
      }
    } else if (setdat["planters_mode"] == 2) {
      planterData = (await eel.getAutoPlanterData()()).planters;
      for (let i = 0; i < planterData.length; i++) {
        const planter = planterData[i];
        if (planter.planter) {
          planterTimersOut += getPlanterHTML(
            planter.planter,
            planter.field,
            due[i] ?? planter.harvest_time,
            i
          );
        }
      }
    }
    const placed = (planterTimersOut.match(/class="planter"/g) || []).length;
    planterTimersOut += planterPlaceholderHTML().repeat(Math.max(0, PLANTER_SLOTS - placed));
    if (!loadTasksPending) planterContainer.innerHTML = planterTimersOut;
  } else {
    planterTimerContainer?.classList.remove("show");
  }
}

const PLANTER_SLOTS = 3;

// An empty slot keeps the rows of a placed planter, so the card never changes size.
function planterPlaceholderHTML() {
  return `
            <div class="planter planter-empty">
                <div class="planter-img-wrap">
                    <img class="planter-img" src="./assets/icons/plastic_planter.png" alt="">
                </div>
                <div class="field-row">
                    <span>Empty</span>
                </div>
                <span class="time">--h --m</span>
                <button class="purple-button" style="margin-top: 0.5rem; padding: 0.3rem 0.6rem; font-size: 0.75rem;" disabled>Reset</button>
            </div>
        `;
}

eel.expose(closeWindow);
function closeWindow() {
  let new_window = open(location, "_self");
  new_window.top.close();
}

function homeIsVisible() {
  const homeTab = document.getElementById("home-tab");
  return !document.hidden && (!homeTab || homeTab.classList.contains("active"));
}

// Seconds planter timers have been held. It grows while they are held, which keeps a countdown still.
let planterHeldSeconds = 0;

function planterSecondsLeft(harvestTime) {
  return harvestTime - (Date.now() / 1000 - planterHeldSeconds);
}

// The backend need not send new task data just because another minute elapsed.
async function refreshPlanterCountdowns() {
  if (!homeIsVisible()) return;
  const panel = document.getElementById("planter-timers-container");
  if (!panel?.classList.contains("show") || panel.classList.contains("d-none")) return;
  const timers = panel.querySelectorAll(".time[data-harvest-time]");
  if (!timers.length) return;
  planterHeldSeconds = await eel.getPlanterHeldSeconds()();
  const due = await eel.getPlanterDueTimes()();
  for (const timer of timers) {
    if (due[timer.dataset.slot] > 0) timer.dataset.harvestTime = due[timer.dataset.slot];
    const text = secondsToMinsAndHours(planterSecondsLeft(Number(timer.dataset.harvestTime)));
    if (timer.textContent === text) continue;
    timer.textContent = text;
    timer.classList.toggle("ready", text === "Ready!");
  }
}

let buttonStateInFlight = false;
async function checkAndUpdateButtonState() {
  if (document.hidden) return;
  refreshPlanterCountdowns();
  if (buttonStateInFlight) return;
  buttonStateInFlight = true;
  try {
    const runState = await eel.getRunState()();
    // keybind and macro mode changes reload settings, which refreshes this cache
    const settings = cachedSettings;
    renderRunButtons(runState, settings);

    // Update the macro mode dropdown to match current settings
    const macroModeDropdown = document.getElementById("macro_mode");
    if (macroModeDropdown && !isUserChangingMode) {
      const currentValue = settings.macro_mode || "normal";
      if (macroModeDropdown.value !== currentValue) {
        macroModeDropdown.value = currentValue;
        refreshVicHopStats();
      }
    }
  } catch (error) {
    console.error("Error checking button state:", error);
  } finally {
    buttonStateInFlight = false;
  }
}

// Start polling for button state updates
let buttonStateInterval;

$("#home-placeholder")
  .load("../htmlImports/tabs/home.html", async () => {
    await loadTasks();
    await updateStartButtonText(cachedSettings);

    // Load recent logs from backend
    try {
      const recentLogs = await eel.getRecentLogs()();
      if (recentLogs && recentLogs.length > 0) {
        appendLogs(recentLogs.map((logEntry) => ({
          time: logEntry.time,
          msg: `${logEntry.title}<br>${logEntry.desc}`,
          color: logEntry.color,
        })));
      }
    } catch (error) {
      console.error("Error loading recent logs:", error);
    }

    const logSearchInput = document.getElementById("log-search-input");
    if (logSearchInput) logSearchInput.addEventListener("input", filterLogs);

    // loadTasks already set the dropdown; log replay can outlast a mode change.
    refreshVicHopStats();

    // Start checking button state every 500ms
    if (!buttonStateInterval) {
      buttonStateInterval = setInterval(checkAndUpdateButtonState, 500);
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden) {
          checkAndUpdateButtonState();
          refreshVicHopStats();
        }
      });
    }
  }) //load home tab
  .on("click", ".home-task-remove", (event) => {
    const row = event.currentTarget.closest(".home-task");
    const { taskId, entry } = row.dataset;
    const rows = homeTaskRows();
    const index = rows.indexOf(row);
    (rows[index + 1] || rows[index - 1])?.querySelector(".home-task-remove").focus({ preventScroll: true });
    row.remove();
    disableHomeTask(taskId, entry);
  })
  .on("dragstart", ".home-task[data-task-id]", (event) => {
    const { taskId } = event.currentTarget.dataset;
    event.originalEvent.dataTransfer.effectAllowed = "move";
    event.originalEvent.dataTransfer.setData("text/plain", taskId);
    // Entries for the same field share one place in the order, so they move together.
    const rows = homeTaskRows().filter((row) => row.dataset.taskId === taskId);
    setTimeout(() => rows.forEach((row) => row.classList.add("dragging")));
  })
  .on("dragover", ".home-tasks", (event) => {
    const rows = homeTaskRows().filter((row) => row.classList.contains("dragging"));
    if (!rows.length) return;
    event.preventDefault();
    const list = document.getElementById("task-list");
    const after = getDragAfterRowElement(list, event.originalEvent.clientY, ".home-task[data-task-id]:not(.dragging)");
    rows.forEach((row) => list.insertBefore(row, after));
  })
  .on("drop", ".home-tasks", (event) => event.preventDefault())
  .on("dragend", ".home-task[data-task-id]", (event) => {
    homeTaskRows().forEach((row) => row.classList.remove("dragging"));
    // dropped outside the list, or Esc: put everything back
    if (event.originalEvent.dataTransfer.dropEffect === "none") reloadEditedTaskList();
    else saveHomeTaskMove(event.currentTarget.dataset.taskId);
  })
  .on("keydown", ".home-task-grip", (event) => {
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const { taskId } = event.currentTarget.closest(".home-task").dataset;
    const rows = homeTaskRows();
    const homeIds = [...new Set(rows.map((row) => row.dataset.taskId))];
    const otherId = homeIds[homeIds.indexOf(taskId) + step];
    if (!otherId) return;
    const others = rows.filter((row) => row.dataset.taskId === otherId);
    const before = step < 0 ? others[0] : others[others.length - 1].nextSibling;
    rows.filter((row) => row.dataset.taskId === taskId).forEach((row) => row.parentElement.insertBefore(row, before));
    event.currentTarget.focus();
    saveHomeTaskMove(taskId);
  })
  .on("click", "#clear-timers-btn", async (event) => {
    const btn = event.currentTarget;
    if (btn.classList.contains("active")) return;
    btn.classList.add("active");
    const setdat = await loadAllSettings();
    if (setdat["planters_mode"] == 1) {
      eel.clearManualPlanters();
    } else if (setdat["planters_mode"] == 2) {
      eel.clearAutoPlanters();
    }
    document
      .getElementById("planter-timers-container")
      .querySelector(".planter-timers").innerHTML = planterPlaceholderHTML().repeat(PLANTER_SLOTS);
    setTimeout(() => {
      btn.classList.remove("active");
    }, 700);
  })
  .on("click", ".reset-planter-btn", async (event) => {
    const btn = event.currentTarget;
    if (btn.classList.contains("active")) return;
    btn.classList.add("active");
    
    const index = parseInt(btn.getAttribute("data-index"));
    const setdat = await loadAllSettings();
    
    if (setdat["planters_mode"] == 1) {
      await eel.resetManualPlanterTimer(index)();
    } else if (setdat["planters_mode"] == 2) {
      await eel.resetAutoPlanterTimer(index)();
    }
    
    const planterElement = btn.closest(".planter");
    if (planterElement) {
      planterElement.parentElement.insertAdjacentHTML("beforeend", planterPlaceholderHTML());
      planterElement.remove();
    }
    
    setTimeout(() => {
      btn.classList.remove("active");
    }, 700);
  })
  .on("click", ".open-report-btn", async (event) => {
    const opened = await eel.openInteractiveReport()();
    if (!opened) {
      alert("The report could not be opened. Other programs may be using ports 8081 to 8090.");
    }
  })
  .on("click", "#clear-logs-btn", async (event) => {
    if (confirm("Are you sure you want to clear all logs?")) {
      await eel.clearRecentLogs()();
      const logs = document.getElementById("logs");
      if (logs) logs.innerHTML = "";
      filterLogs();
    }
  })
  .on("click", "#export-logs-btn", async (event) => {
    try {
      const recentLogs = await eel.getRecentLogs()();
      if (!recentLogs || recentLogs.length === 0) {
        alert("No logs to export.");
        return;
      }

      let logText = "Fuzzy Macro Logs\n";
      logText += "================\n\n";

      recentLogs.forEach((logEntry) => {
        const time = logEntry.time || "";
        const title = logEntry.title || "";
        const desc = logEntry.desc ? logEntry.desc.replace(/<br>/g, "\n") : "";
        logText += `[${time}] ${title}\n${desc}\n\n`;
      });

      const blob = new Blob([logText], { type: "text/plain" });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `fuzzy_macro_logs_${new Date()
        .toISOString()
        .slice(0, 19)
        .replace(/:/g, "-")}.log`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (error) {
      console.error("Error exporting logs:", error);
      alert("Failed to export logs.");
    }
  });

//start/stop and the mode picker are on the Home tab with the sidebar, or in the top bar
$(document)
  .on("click", "#start-btn", async (event) => {
    const settings = await loadAllSettings();
    const stopKey = settings.stop_keybind || "F3";
    const runState = await eel.getRunState()();
    const startBtn = document.getElementById("start-btn");
    const stopBtn = document.getElementById("stop-btn");

    if (runState === 6) {
      // Paused -> resume
      await eel.resume()();
      // Update button state optimistically (show stop button immediately)
      if (startBtn) startBtn.classList.add("d-none");
      if (stopBtn) {
        stopBtn.classList.remove("d-none");
        stopBtn.disabled = false;
        stopBtn.textContent = `Stop [${stopKey}]`;
      }
    } else {
      // Stopped -> start
      const result = await eel.start()();
      if (result && result.ok === false) {
        alert(result.message);
        return;
      }
      // Update button state optimistically (show stop button immediately)
      if (startBtn) startBtn.classList.add("d-none");
      if (stopBtn) {
        stopBtn.classList.remove("d-none");
        stopBtn.disabled = false;
        stopBtn.textContent = `Stop [${stopKey}]`;
      }
    }
  })
  .on("click", "#stop-btn", async (event) => {
    //stop button - stops the macro completely
    const startBtn = document.getElementById("start-btn");
    const stopBtn = document.getElementById("stop-btn");
    if (startBtn) startBtn.classList.add("d-none");
    if (stopBtn) {
      stopBtn.classList.remove("d-none");
      stopBtn.disabled = true;
      stopBtn.textContent = "Stopping...";
    }
    await eel.stop()();
  })
  .on("change", "#macro_mode", async (event) => {
    // Set flag to prevent updates during user interaction
    isUserChangingMode = true;

    try {
      const selectedValue = event.currentTarget.value;

      await eel.saveGeneralSetting("macro_mode", selectedValue)();

      // Reload tasks to reflect the change
      await loadTasks();
      await refreshVicHopStats();
    } finally {
      // Clear the flag after a short delay to allow any pending updates
      setTimeout(() => {
        isUserChangingMode = false;
      }, 100);
    }
  });


function syncHomePanels() {
  const panel = document.getElementById("vic-hop-stats");
  if (!panel) return false;
  const visible = document.getElementById("macro_mode")?.value === "vic";
  panel.classList.toggle("d-none", !visible);
  document.getElementById("planter-timers-container")?.classList.toggle("d-none", visible);
  return visible;
}

let vicHopStatsInFlight = false;
async function refreshVicHopStats() {
  if (!syncHomePanels() || !homeIsVisible() || vicHopStatsInFlight) return;
  vicHopStatsInFlight = true;
  try {
    const rows = await eel.getVicHopStats()();
    const body = document.getElementById("vic-hop-stats-body");
    if (!body) return;
    body.replaceChildren(...rows.map(values => {
      const row = document.createElement("tr");
      values.forEach((value, index) => {
        const cell = document.createElement(index === 0 ? "th" : "td");
        if (index === 0) cell.scope = "row";
        cell.textContent = String(value);
        cell.style.padding = "0.35rem 0.75rem";
        cell.style.textAlign = index === 0 ? "left" : "right";
        row.appendChild(cell);
      });
      return row;
    }));
  } catch (error) {
    console.warn("Could not refresh Vic Hop statistics", error);
  } finally {
    vicHopStatsInFlight = false;
  }
}
$("#tabs-placeholder").on("click", "#home-tab", refreshVicHopStats);
setInterval(() => {
  if (homeIsVisible()) refreshVicHopStats();
}, 5000);
