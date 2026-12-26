//set a run button's hotkey and state, touching the page only when they change. The icon stands for the name, which shows on hover
function setRunButton(button, name, key, state = "") {
  const stateEl = button.querySelector(".run-state");
  const keyEl = button.querySelector(".run-key");
  if (stateEl.textContent !== state) stateEl.textContent = state;
  if (keyEl.textContent !== key) keyEl.textContent = key;
  // hidden on narrow windows, so the tooltip says the state too
  const title = [state, name, key && `[${key}]`].filter(Boolean).join(" ");
  if (button.title === title) return;
  button.title = title;
  button.setAttribute("aria-label", title);
}

//show the start/stop and pause buttons for a run state (0 = stopping, 1 = starting, 2 = running, 3 = stopped, 4 = reconnecting, 6 = paused)
function renderRunButtons(runState, settings) {
  const startBtn = document.getElementById("start-btn");
  const stopBtn = document.getElementById("stop-btn");
  const pauseBtn = document.getElementById("pause-btn");
  // Starting and reconnecting still belong to a session, so Stop stays available through both.
  const active = [0, 1, 2, 4, 6].includes(runState);

  startBtn.classList.toggle("d-none", active);
  stopBtn.classList.toggle("d-none", !active);
  // Stopping: keep the button disabled until backend cleanup finishes
  stopBtn.disabled = runState === 0;
  setRunButton(startBtn, "Start", settings.start_keybind || "F1");
  if (runState === 0) setRunButton(stopBtn, "", "", "Stopping...");
  else setRunButton(stopBtn, "Stop", settings.stop_keybind || "F3", { 1: "Starting...", 4: "Reconnecting..." }[runState]);

  const paused = runState === 6;
  const pauseName = `${paused ? "Unpause" : "Pause"} [${settings.pause_keybind || "F2"}]`;
  pauseBtn.disabled = runState !== 2 && !paused;
  pauseBtn.classList.toggle("paused", paused);
  pauseBtn.title = pauseName;
  pauseBtn.setAttribute("aria-label", pauseName);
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

const LOG_FILTERS = {
  gathering: /^(Gathering|Sprouts|Fireflies|Pattern Sync|Cooldown gathering|Badge gathering|Walking back to hive)\b/,
  collecting: /^(Collected|Collecting|Looting)\b/,
  kills: /^(Attacking|Defeated|Damaging|Died to|Could not kill|Stump Snail|Stinger Hunt|Vicious Bee|Vic Hop)\b/,
};
// Red and orange mark problems, except on these routine messages.
const PROBLEM_COLORS = ["D22B2B", "FFA500"];
const NOT_A_PROBLEM = /on cooldown|interrupt|requested during|^(Macro (Stopped|Paused)|Macro Standby (Ended|Disabled)|Task (Skipped|Reset)|Stream Stopped|Server Hop)\b/i;

let logFilter = "";
let logEntryCount = 0;

// Split a message into what happened, what it happened to and the details.
function readLogMessage(title, desc) {
  const text = title || desc;
  const detail = title ? desc : "";
  let match = text.match(/^([A-Z]\w+(?: \w+)?): ([\s\S]+)$/);
  if (match && match[1].length <= 16) {
    const [, action, rest] = match;
    const details = title.startsWith("Gathering") ? detail.replace(/ - /g, ", ") : detail;
    if (/^(ended|interrupted)$/i.test(rest)) return [`${action} ${rest.toLowerCase()}`, "", details];
    const extra = rest.match(/^(.+?), (\w+(?: \w+)?: [\s\S]+)$/); // "Blue Booster, Boosted Field: Pine Tree"
    return extra && !title ? [action, extra[1], extra[2]] : [action, rest, details];
  }
  if (title) return [title, "", desc];
  match = text.match(/^(Placed|Placing|Planting|Collected|Claimed|Crafted|Reached|Found|Tapped|Fed|Used|Offered) ([\s\S]+)$/);
  if (match) return [match[1], match[2], ""];
  match = text.match(/^([^,;:.]{3,16})[,;] ([\s\S]+)$/); // "Can't find hive, resetting"
  if (match) return [match[1], "", match[2][0].toUpperCase() + match[2].slice(1)];
  return [text, "", ""];
}

function appendLogText(element, text) {
  // Only our own docs links become buttons; the rest stays plain text.
  text.split(DOCS_LINK).forEach((piece, index) => {
    if (index % 2 === 0) return element.append(piece);
    const link = document.createElement("button");
    link.type = "button";
    link.className = "log-docs-link";
    link.dataset.docs = piece;
    link.textContent = `fuzzymacro.com/docs/${piece}`;
    element.append(link);
  });
}

// Message colors are picked for Discord, so move them toward the theme's text color until they can be read.
function paintLogEntry(entry, theme = currentThemeColors()) {
  const surface = luminance(theme.gui_color_section);
  const color = "#" + entry.dataset.color;
  let shown = color;
  for (let mix = 0.1; mix <= 1; mix += 0.1) {
    const [low, high] = [surface, luminance(shown)].sort((a, b) => a - b);
    if ((high + 0.05) / (low + 0.05) >= 5) break;
    shown = toHex(mixHex(color, theme.gui_color_text, mix));
  }
  entry.style.setProperty("--log-color", shown);
}

new MutationObserver(() => {
  const theme = currentThemeColors();
  document.querySelectorAll(".log-msg").forEach((entry) => paintLogEntry(entry, theme));
}).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "style"] });

function toggleLogEntry(entry, open) {
  entry.classList.toggle("open", open);
  entry.querySelector(".log-time").setAttribute("aria-expanded", open);
}

function createLogEntry(time = "", msg = "", color = "") {
  // Python joins title and description with <br>
  const [title, ...rest] = msg.split("<br>");
  const desc = rest.join("\n");
  const text = [title, desc].filter(Boolean).join(" ");
  const [action, target, detail] = readLogMessage(title, desc);

  const entry = document.createElement("div");
  entry.className = "log-msg";
  entry.dataset.color = /^[0-9a-f]{6}$/i.test(color) ? color : "89CFF0";
  entry.searchText = `${time} ${text}`.toLocaleLowerCase();
  entry.stripe = logEntryCount++ % 2 === 1;
  entry.filters = Object.keys(LOG_FILTERS).filter((name) => LOG_FILTERS[name].test(text));
  if (PROBLEM_COLORS.includes(color) && !NOT_A_PROBLEM.test(text)) {
    entry.filters.push("problem");
    entry.classList.add("problem");
  }

  const timeEl = document.createElement("button");
  timeEl.type = "button";
  timeEl.className = "log-time";
  timeEl.title = "Show the full message";
  timeEl.textContent = time;
  const actionEl = document.createElement("span");
  actionEl.className = "log-action";
  appendLogText(actionEl, action);
  entry.append(timeEl, actionEl);
  if (target || detail) {
    const whatEl = document.createElement("span");
    whatEl.className = "log-what";
    if (target) {
      const targetEl = document.createElement("b");
      appendLogText(targetEl, target);
      whatEl.append(targetEl, " ");
    }
    appendLogText(whatEl, detail);
    entry.append(whatEl);
  }
  toggleLogEntry(entry, !!entry.querySelector(".log-docs-link")); // a guide link must not be cut off
  paintLogEntry(entry);
  return entry;
}

// Newest first
function appendLogs(entries) {
  const logs = document.getElementById("logs");
  if (!logs || !Array.isArray(entries) || entries.length === 0) return;

  const { scrollTop, scrollHeight } = logs;
  entries.slice(-MAX_LOG_ENTRIES).forEach((entry) => logs.prepend(createLogEntry(entry.time, entry.msg, entry.color)));
  filterLogs();
  // Someone reading older entries stays where they are.
  if (scrollTop > 0) logs.scrollTop = scrollTop + logs.scrollHeight - scrollHeight;
  while (logs.childElementCount > MAX_LOG_ENTRIES) {
    logs.lastElementChild.remove();
  }
  updateLogCounts();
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
  const filtering = terms.length > 0 || logFilter !== "";
  let shown = 0;
  Array.from(logs.children).forEach((entry) => {
    entry.hidden = !(
      terms.every((term) => entry.searchText.includes(term)) &&
      (!logFilter || entry.filters.includes(logFilter))
    );
    if (!entry.hidden) shown += 1;
    entry.classList.toggle("stripe", filtering ? shown % 2 === 1 : entry.stripe);
  });
  updateLogCounts();
}

function updateLogCounts() {
  const logs = document.getElementById("logs");
  const entries = Array.from(logs.children);
  const shown = entries.filter((entry) => !entry.hidden).length;
  document.getElementById("log-search-status").textContent =
    getLogSearchTerms().length ? `${shown} of ${entries.length}` : "";
  document.getElementById("log-problem-count").textContent =
    entries.filter((entry) => entry.filters.includes("problem")).length || "";
  if (shown) delete logs.dataset.empty;
  else logs.dataset.empty = entries.length ? "No matching logs" : "No logs yet";
}

function toggleLogShareMenu(open) {
  document.getElementById("log-share-menu").hidden = !open;
  document.getElementById("share-logs-btn").setAttribute("aria-expanded", open);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    const area = document.createElement("textarea");
    area.value = text;
    document.body.append(area);
    area.select();
    const copied = document.execCommand("copy");
    area.remove();
    return copied;
  }
}

//returns a html string for the task
//taskId: its id in the task priority order; rows without one can't be moved or disabled
//entry: which gather list entry the row is, when a field can have several
//icon: the task id whose icon to show, for rows that can't be moved
function taskHTML(title, desc = "", taskId = "", entry = "", icon = taskId) {
  const name = escapeHtml(toTitleCase(taskId.replace(/^(gather|collect|kill|quest|badge)_/, "").replaceAll("_", " ")));
  const grip = `<span class="home-task-grip" role="button" tabindex="0" title="Drag to reorder" aria-label="Move ${name}. Use the up and down arrow keys."><svg viewBox="0 0 10 16" width="10" height="16" fill="currentColor" aria-hidden="true"><circle cx="2" cy="2" r="1.5" /><circle cx="8" cy="2" r="1.5" /><circle cx="2" cy="8" r="1.5" /><circle cx="8" cy="8" r="1.5" /><circle cx="2" cy="14" r="1.5" /><circle cx="8" cy="14" r="1.5" /></svg></span>`;
  const remove = `<button type="button" class="home-task-remove" title="Disable ${name}" aria-label="Disable ${name}">&times;</button>`;
  return `
    <div class="home-task"${taskId ? ` data-task-id="${escapeHtml(taskId)}" data-entry="${entry}" draggable="true"` : ""}>
        ${taskId ? grip : ""}
        ${icon ? itemIcon(TASK_ICONS, icon, desc) : ""}
        <div class="home-task-text">
            <span>${toTitleCase(desc)}</span>
            <span class="home-task-type">${title}</span>
        </div>
        ${taskId ? remove : ""}
    </div>
    `;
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
      renderGatherTabs({ ...settings, fields_enabled: value });
    } else {
      loadInputs({ [id]: value });
      if (id === "planters_mode" && document.getElementById(id)) changePlanterMode(false);
    }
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

  if (setdat.macro_mode === "field") {
    out += taskHTML("Field Only Mode", "Gathering in fields only");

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

    let gatherIndex = 1;
    for (const taskId of fieldOnlyTasks) {
      const fieldName = taskId.replace("gather_", "").replace("_", " ");
      out += taskHTML(
        `Gather ${gatherIndex}`,
        escapeHtml(fieldName),
        taskId
      );
      gatherIndex++;
    }

    setTaskListHTML(out);
    return;
  }

  if (setdat.macro_mode === "quest") {
    out += taskHTML("Quest Mode", "Doing quests only");

    // Add quest tasks that are enabled
    const questTasks = [
      { key: "honey_bee_quest", name: "Honey Bee Quest" },
      { key: "bucko_bee_quest", name: "Bucko Bee Quest" },
      { key: "riley_bee_quest", name: "Riley Bee Quest" },
      { key: "panda_bear_quest", name: "Panda Bear Quest" },
      { key: "science_bear_quest", name: "Science Bear Quest" },
      { key: "mother_bear_quest", name: "Mother Bear Quest" },
      { key: "onett_quest", name: "Onett Quest" },
      { key: "spirit_bear_quest", name: "Spirit Bear Quest" },
      { key: "polar_bear_quest", name: "Polar Bear Quest" },
      { key: "brown_bear_quest", name: "Brown Bear Quest" },
      { key: "black_bear_quest", name: "Black Bear Quest" },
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
        out += taskHTML("Quest", quest.name.replace(" Quest", ""), quest.id);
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

  // Boost and Resources modes show only their own task types (same rule as the macro loop)
  const boosters = ["collect_blue_booster", "collect_red_booster", "collect_mountain_booster"];
  const modeRunsTask = {
    boost: (id) => id.startsWith("gather_") || id === "auto_field_boost" || boosters.includes(id),
    resources: (id) =>
      id.startsWith("kill_") || id.startsWith("collect_") || ["ant_challenge", "stinger_hunt", "mondo_buff"].includes(id),
  }[setdat.macro_mode];
  if (setdat.macro_mode === "boost") {
    out += taskHTML("Boost Mode", "Boosters, boost buffs and gathering only");
  } else if (setdat.macro_mode === "resources") {
    out += taskHTML("Resources Mode", "Kills and collects only");
  }

  // Get priority order from settings, or use default order if not set
  const priorityOrder = (setdat.task_priority_order || []).filter((id) => !modeRunsTask || modeRunsTask(id));

  function blenderItems() {
    const items = new Set();
    for (let i = 1; i <= setdat.blender_slots; i++) {
      const item = setdat[`blender_item_${i}`];
      if (item && item !== "none") items.add(escapeHtml(item.replaceAll("_", " ")));
    }
    return [...items].join(", ") || "Blender";
  }

  function getTaskDisplayInfo(taskId) {
    if (taskId.startsWith("collect_") && !boosters.includes(taskId)) {
      const collectName = taskId.replace("collect_", "");

      // Handle special cases
      if (collectName === "sticker_stack") {
        if (!setdat.sticker_stack) return { enabled: false };
        return {
          enabled: true,
          title: "Boost",
          desc: "Sticker Stack",
        };
      }

      if (collectName === "sprouts") {
        if (!setdat.sprouts_enable) return { enabled: false };
        return {
          enabled: true,
          title: "Collect",
          desc: "Sprouts",
        };
      }

      if (collectName === "sticker_sprout") {
        if (!setdat.sticker_sprout_watch) return { enabled: false };
        return {
          enabled: true,
          title: "Collect",
          desc: "Sticker Sprout",
        };
      }

      // Regular collect items
      if (!setdat[collectName]) return { enabled: false };
      return {
        enabled: true,
        title: "Collect",
        desc: toTitleCase(collectName.replaceAll("_", " ")),
      };
    }

    if (taskId.startsWith("kill_")) {
      const mob = taskId.replace("kill_", "");
      // Check if this mob is enabled
      if (!setdat[mob]) return { enabled: false };
      const displayName = mob === "rhinobeetle" ? "rhino beetle" : mob;
      return {
        enabled: true,
        title: "Kill",
        desc: toTitleCase(displayName.replaceAll("_", " ")),
      };
    }

    if (taskId.startsWith("quest_")) {
      const questName = taskId.replace("quest_", "");
      const questKey = `${questName}_quest`;
      if (!setdat[questKey]) return { enabled: false };
      return {
        enabled: true,
        title: "Quest",
        desc: toTitleCase(questName.replaceAll("_", " ")),
      };
    }

    if (taskId.startsWith("badge_")) {
      const badgeName = taskId.replace("badge_", "");
      if (!setdat[`${badgeName}_badge`]) return { enabled: false };
      return {
        enabled: true,
        title: "Badge",
        desc: toTitleCase(badgeName.replaceAll("_", " ")),
      };
    }

    // Special tasks
    if (taskId === "blender") {
      if (!setdat.blender_enable) return { enabled: false };
      return {
        enabled: true,
        title: "Blender",
        desc: blenderItems(),
      };
    }

    if (taskId === "planters") {
      if (!setdat.planters_mode) return { enabled: false };
      const type = setdat.planters_mode == 1 ? "Manual" : "Auto";
      return {
        enabled: true,
        title: type,
        desc: "Planters",
      };
    }

    if (taskId === "mondo_buff") {
      if (!setdat.mondo_buff) return { enabled: false };
      return {
        enabled: true,
        title: "Kill",
        desc: "Mondo",
      };
    }

    if (taskId === "stinger_hunt") {
      if (!setdat.stinger_hunt) return { enabled: false };
      return {
        enabled: true,
        title: "Kill",
        desc: "Stinger Hunt",
      };
    }

    if (taskId === "auto_field_boost") {
      if (!setdat.Auto_Field_Boost) return { enabled: false };
      return {
        enabled: true,
        title: "Boost",
        desc: "Auto Field Boost",
      };
    }

    if (taskId === "ant_challenge") {
      if (!setdat.ant_challenge) return { enabled: false };
      return {
        enabled: true,
        title: "Collect",
        desc: "Ant Challenge",
      };
    }

    // Field boosters (blue_booster, red_booster, mountain_booster)
    if (boosters.includes(taskId)) {
      const boosterName = taskId.replace("collect_", "");
      if (!setdat[boosterName]) return { enabled: false };
      return {
        enabled: true,
        title: "Boost",
        desc: toTitleCase(boosterName.replaceAll("_", " ")),
      };
    }

    return { enabled: false };
  }

  if (setdat.macro_mode === "bug") {
    out += taskHTML("Bug Run Mode", "Doing bug runs only (including bosses)");
    for (const taskId of priorityOrder) {
      if (!(taskId.startsWith("kill_") || taskId === "ant_challenge" || taskId === "stinger_hunt")) continue;
      const taskInfo = getTaskDisplayInfo(taskId);
      if (taskInfo.enabled) out += taskHTML(taskInfo.title, taskInfo.desc, taskId);
    }
    setTaskListHTML(out);
    return;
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
              escapeHtml(field),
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
    for (const k of Object.keys(questGiverEmojis)) {
      if (!setdat[k]) continue;
      out += taskHTML(
        "Quest",
        toTitleCase(k.replace("_quest", "").replaceAll("_", " ")),
        "",
        "",
        `quest_${k.replace("_quest", "")}`
      );
    }

    //load collect
    for (const k of Object.keys(collectEmojis)) {
      if (!setdat[k]) continue;
      out += taskHTML("Collect", toTitleCase(k.replaceAll("_", " ")), "", "", TASK_ICONS[k.toLowerCase()] ? k.toLowerCase() : `collect_${k}`);
    }
    //blender
    if (setdat["blender_enable"]) {
      out += taskHTML("Blender", blenderItems(), "", "", "blender");
    }
    //planters
    if (setdat["planters_mode"]) {
      const type = setdat["planters_mode"] == 1 ? "Manual" : "Auto";
      out += taskHTML(type, "Planters", "", "", "planters");
    }
    //load kill
    for (const k of Object.keys(killEmojis)) {
      if (!setdat[k]) continue;
      const name = k === "rhinobeetle" ? "rhino beetle" : k.replaceAll("_", " ");
      out += taskHTML("Kill", toTitleCase(name), "", "", TASK_ICONS[k] ? k : `kill_${k}`);
    }
    //load field boosters
    for (const k of Object.keys(fieldBoosterEmojis)) {
      if (!setdat[k]) continue;
      out += taskHTML(
        "Collect Buff",
        toTitleCase(k.replaceAll("_", " ")),
        "",
        "",
        `collect_${k}`
      );
    }
    //load sticker stack
    for (const k of Object.keys(stickerStackIcon)) {
      if (!setdat[k]) continue;
      out += taskHTML(
        "Collect Buff",
        "Sticker Stack",
        "",
        "",
        "collect_sticker_stack"
      );
    }

    //load gather tasks (enabled fields)
    for (let i = 0; i < setdat.fields_enabled.length; i++) {
      if (setdat.fields_enabled[i]) {
        const field = setdat.fields[i];
        out += taskHTML(`Gather ${i + 1}`, escapeHtml(field), "", "", `gather_${field.replaceAll(" ", "_")}`);
      }
    }
  }

  setTaskListHTML(out);

  function getPlanterHTML(planter, field, harvestTime, index, placedTime = 0) {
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
                <div class="planter-info">
                    <span class="planter-field">${toTitleCase(field)}</span>
                    <span data-harvest-time="${Number(harvestTime)}" data-placed-time="${Number(placedTime) || 0}" data-slot="${index}" class="time ${timeRemaining == "Ready!" ? "ready" : ""}">${timeRemaining}</span>
                    ${placedTime > 0 ? `<div class="planter-bar"><div style="width: ${planterProgress(placedTime, harvestTime)}%"></div></div>` : ""}
                </div>
                <button class="bar-button reset-planter-btn" data-index="${index}">Reset</button>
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
            i,
            planter.placed_time
          );
        }
      }
    }
    const placed = (planterTimersOut.match(/class="planter"/g) || []).length;
    planterTimersOut += planterPlaceholderHTML().repeat(Math.max(0, PLANTER_SLOTS - placed));
    if (!loadTasksPending) planterContainer.innerHTML = planterTimersOut;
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
                <div class="planter-info">
                    <span class="planter-field">Empty</span>
                </div>
                <button class="bar-button" disabled>Reset</button>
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

// How far a planter has grown, in percent
function planterProgress(placedTime, harvestTime) {
  const total = harvestTime - placedTime;
  if (total <= 0) return 100;
  return Math.max(0, Math.min(100, 100 - (100 * planterSecondsLeft(harvestTime)) / total));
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
    const harvestTime = Number(timer.dataset.harvestTime);
    const bar = timer.parentElement.querySelector(".planter-bar > div");
    if (bar) bar.style.width = `${planterProgress(Number(timer.dataset.placedTime), harvestTime)}%`;
    const text = secondsToMinsAndHours(planterSecondsLeft(harvestTime));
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

let buttonStateInterval;

$("#home-placeholder")
  .load("../htmlImports/tabs/home.html", async () => {
    await loadTasks();
    await updateStartButtonText(cachedSettings);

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
  .on("click", "#share-logs-btn", () => {
    toggleLogShareMenu(document.getElementById("log-share-menu").hidden);
  })
  .on("click", "#copy-logs-btn", async (event) => {
    const label = event.currentTarget.querySelector("span");
    try {
      if (!(await copyText(await eel.exportLogs()()))) throw new Error("the browser refused to copy");
      label.textContent = "Copied";
      setTimeout(() => {
        toggleLogShareMenu(false);
        label.textContent = "Copy logs";
      }, 1000);
    } catch (error) {
      console.error("Error copying logs:", error);
      alert("Could not copy the logs. Use Export as file instead.");
    }
  })
  .on("click", "#export-logs-btn", async () => {
    try {
      const url = URL.createObjectURL(new Blob([await eel.exportLogs()()], { type: "text/plain" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `fuzzy_macro_logs_${new Date().toISOString().slice(0, 19).replace(/:/g, "-")}.log`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toggleLogShareMenu(false);
    } catch (error) {
      console.error("Error exporting logs:", error);
      alert("Failed to export logs.");
    }
  })
  .on("click", ".log-filters button", (event) => {
    logFilter = event.currentTarget.dataset.filter;
    document.querySelectorAll(".log-filters button").forEach((button) => {
      button.setAttribute("aria-pressed", button === event.currentTarget);
    });
    filterLogs();
    document.getElementById("logs").scrollTop = 0;
  })
  .on("click", ".log-msg", (event) => {
    // not when following a guide link or selecting text
    if (event.target.closest(".log-docs-link") || String(getSelection())) return;
    toggleLogEntry(event.currentTarget, !event.currentTarget.classList.contains("open"));
  });

$(document)
  .on("click", (event) => {
    if (document.getElementById("log-share-menu") && !event.target.closest(".log-share")) toggleLogShareMenu(false);
  })
  .on("keydown", (event) => {
    if (event.key !== "Escape" || document.getElementById("log-share-menu")?.hidden !== false) return;
    toggleLogShareMenu(false);
    document.getElementById("share-logs-btn").focus();
  });

//the run controls are in the bar
$(document)
  .on("click", "#start-btn", async (event) => {
    const settings = await loadAllSettings();
    const result = await eel.start()();
    if (result && result.ok === false) {
      alert(result.message);
      return;
    }
    // Update button state optimistically (show stop button immediately)
    renderRunButtons(2, settings);
  })
  .on("click", "#stop-btn", async (event) => {
    //stop button - stops the macro completely
    renderRunButtons(0, {});
    await eel.stop()();
  })
  .on("click", "#pause-btn", async (event) => {
    if (event.currentTarget.classList.contains("paused")) await eel.resume()();
    else await eel.pause()();
    await checkAndUpdateButtonState();
  })
  .on("change", "#macro_mode", async (event) => {
    // Set flag to prevent updates during user interaction
    isUserChangingMode = true;

    try {
      const selectedValue = event.currentTarget.value;

      await eel.saveGeneralSetting("macro_mode", selectedValue)();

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
