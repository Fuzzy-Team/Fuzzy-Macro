/*
=============================================
Mini Window (mini.html)
=============================================
A small window with the run state, the current task, the run buttons, the Hotbar Buff tool
and Alt Sync's Send To Field. gui.py opens it (Config > App Settings > Mini Window, or
Hide on Run), keeps it on top and fits its window to the page.
*/

const miniEls = {
  dot: document.getElementById("mini-dot"),
  state: document.getElementById("mini-state"),
  task: document.getElementById("mini-task"),
  run: document.getElementById("mini-run-btn"),
  pause: document.getElementById("mini-pause-btn"),
  message: document.getElementById("mini-message"),
  hotbarState: document.getElementById("mini-hotbar-state"),
  hotbar: document.getElementById("mini-hotbar-btn"),
  hotbarPause: document.getElementById("mini-hotbar-pause-btn"),
  alts: document.getElementById("mini-alts"),
  altField: document.getElementById("mini-alt-field"),
  altButtons: document.getElementById("mini-alt-buttons"),
  altStatus: document.getElementById("mini-alt-status"),
  onTop: document.getElementById("mini-on-top"),
  full: document.getElementById("mini-full-btn"),
};
let miniKeys = { start: "F1", pause: "F2", stop: "F3", hotbar: "F4" };
let miniMode = "";
const MINI_MODE_LABELS = {
  normal: "Normal Mode",
  alt: "Alt Mode",
  field: "Field Mode",
  quest: "Quest Mode",
  bug: "Bug Run Mode",
  boost: "Boost Mode",
  resources: "Resources Mode",
  vic: "Vic Hop Mode",
};
const HOTBAR_LABELS = { running: "Running", paused: "Paused", stopping: "Stopping…" };
let miniRunState = null;
let miniHotbarState = "idle";
let miniAltNumbers = [];
let miniPendingAlts = {}; // alt number -> { at: when the send started (seconds), warned }
const ALT_RESULT_WAIT = 30; // seconds before a send with no recorded result is reported as unknown
const ALT_RESULT_GIVE_UP = 600; // seconds after which the send is no longer checked

const keyLabel = (key) => (key ? ` [${key}]` : "");

// The run buttons are icons to save room. Each keeps its name and keybind as an accessible label and a tooltip.
const MINI_ICONS = {
  start: '<path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  pause: '<rect x="6.5" y="5" width="3.8" height="14" rx="1"/><rect x="13.7" y="5" width="3.8" height="14" rx="1"/>',
};

function setIconButton(button, icon, label) {
  if (button.dataset.icon !== icon) {
    button.dataset.icon = icon;
    button.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true" focusable="false">${MINI_ICONS[icon]}</svg>`;
  }
  button.setAttribute("aria-label", label);
  button.title = label;
}
const titleCase = (text) => String(text).replace(/\b\w/g, (c) => c.toUpperCase());

// The run states are listed in gui.py: 0 stopping, 1 starting, 2 running, 3 stopped, 4 reconnecting, 6 paused
function renderMini(status) {
  const state = status.runState;
  miniRunState = state;
  document.body.dataset.runState = state;
  miniEls.state.textContent = status.label;
  // the task while running, otherwise the mode Start would run
  const detail = status.task || (state === 3 ? miniMode : "");
  miniEls.task.textContent = detail;
  miniEls.task.hidden = !detail;
  miniEls.onTop.checked = status.onTop;

  // One button starts and stops; Pause only shows while there is a run to pause
  const stopped = state === 3;
  if (stopped) setIconButton(miniEls.run, "start", `Start${keyLabel(miniKeys.start)}`);
  else setIconButton(miniEls.run, "stop", `Stop${keyLabel(miniKeys.stop)}`);
  miniEls.run.classList.toggle("is-stop", !stopped);
  miniEls.run.disabled = state === 0;
  miniEls.pause.hidden = state !== 2 && state !== 6;
  // Paused shows the play icon, as the way to carry on
  setIconButton(miniEls.pause, state === 6 ? "start" : "pause", `${state === 6 ? "Unpause" : "Pause"}${keyLabel(miniKeys.pause)}`);

  // The Hotbar Buff tool only starts while the macro is stopped
  miniHotbarState = status.hotbarBuff;
  const hotbarOn = miniHotbarState === "running" || miniHotbarState === "paused";
  miniEls.hotbarState.textContent = HOTBAR_LABELS[miniHotbarState] || (stopped ? "Off" : "Needs the macro stopped");
  if (hotbarOn) setIconButton(miniEls.hotbar, "stop", `Stop Hotbar Buff${keyLabel(miniKeys.stop)}`);
  else setIconButton(miniEls.hotbar, "start", `Start Hotbar Buff${keyLabel(miniKeys.hotbar)}`);
  miniEls.hotbar.disabled = miniHotbarState === "stopping" || (!hotbarOn && !stopped);
  miniEls.hotbarPause.hidden = !hotbarOn;
  const hotbarPaused = miniHotbarState === "paused";
  setIconButton(miniEls.hotbarPause, hotbarPaused ? "start" : "pause", `${hotbarPaused ? "Unpause" : "Pause"} Hotbar Buff${keyLabel(miniKeys.pause)}`);
}

let miniRefreshInFlight = false;
let miniAltInFlight = false;
let miniSettingsInFlight = false;
let miniPollTimer = null;
const MINI_POLL_ACTIVE_MS = 1000;
const MINI_POLL_IDLE_MS = 2000;

function nextMiniPollDelay() {
  const activeRun = miniRunState !== null && miniRunState !== 3;
  const activeHotbar = miniHotbarState === "running" || miniHotbarState === "paused" || miniHotbarState === "stopping";
  const hasPendingAlts = Object.keys(miniPendingAlts).length > 0;
  return activeRun || activeHotbar || hasPendingAlts ? MINI_POLL_ACTIVE_MS : MINI_POLL_IDLE_MS;
}

function scheduleMiniPoll(delayMs = nextMiniPollDelay()) {
  if (miniPollTimer) clearTimeout(miniPollTimer);
  miniPollTimer = setTimeout(pollMiniTick, delayMs);
}

async function pollMiniTick() {
  miniPollTimer = null;
  if (document.hidden) return;
  // An outstanding Alt status request must not stall the run controls.
  refreshAltStatus().catch(() => {});
  await refreshMini();
  fitMiniToContent();
  if (!miniPollTimer && !document.hidden) scheduleMiniPoll();
}

let miniRefreshVersion = 0;
async function refreshMini(force = false) {
  if (miniRefreshInFlight && !force) return;
  const request = ++miniRefreshVersion;
  miniRefreshInFlight = true;
  try {
    const status = await eel.getMiniStatus()();
    if (request === miniRefreshVersion) renderMini(status);
  } catch (error) {
    if (request === miniRefreshVersion) miniEls.state.textContent = "Not connected";
  } finally {
    if (request === miniRefreshVersion) miniRefreshInFlight = false;
  }
}

async function refreshAltStatus() {
  if (miniAltInFlight) return;
  const pending = Object.entries(miniPendingAlts);
  if (!pending.length) return;
  miniAltInFlight = true;
  try {
    const status = await eel.getTadAltStatus()();
    const now = Date.now() / 1000;
    for (const [number, send] of pending) {
      if (miniPendingAlts[number] !== send) continue;
      const entry = status[number];
      if (entry?.at && entry.at >= send.at) {
        const field = titleCase(entry.field);
        miniEls.altStatus.textContent = entry.sent
          ? `Sent Alt ${number} to ${field}.`
          : `Could not send Alt ${number} to ${field}.`;
      } else if (now - send.at > ALT_RESULT_GIVE_UP) {
        // Nothing came back in ten minutes, so stop checking. Say so if the warning was never shown
        // (e.g. the computer slept), so a cancelled send doesn't keep reading "Sending…".
        if (!send.warned) miniEls.altStatus.textContent = `No result for Alt ${number}. It may not have been sent.`;
      } else {
        if (now - send.at > ALT_RESULT_WAIT && !send.warned) {
          // No result was recorded yet, e.g. starting the macro cancelled the send. Don't claim it worked,
          // and keep checking in case a slow send (a long Restart Delay) reports later.
          send.warned = true;
          miniEls.altStatus.textContent = `No result for Alt ${number} yet. It may not have been sent.`;
        }
        continue; // the send is still on its way
      }
      if (miniPendingAlts[number] === send) delete miniPendingAlts[number];
    }
  } finally {
    miniAltInFlight = false;
  }
}

// Alt Sync's Send To Field, for the alts that are on and have a webhook
async function loadMiniAlts(settings, request) {
  const numbers = settings.tad_alt_sync_enabled
    ? [1, 2, 3].filter((n) => settings[`tad_alt_${n}_enabled`] && String(settings[`tad_alt_${n}_webhook`] || "").trim())
    : [];
  miniEls.alts.hidden = !numbers.length;
  if (String(numbers) !== String(miniAltNumbers)) {
    miniAltNumbers = numbers;
    miniEls.altButtons.replaceChildren(
      ...numbers.map((number) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn-cancel";
        button.textContent = `Alt ${number}`;
        button.setAttribute("aria-label", `Send Alt ${number} to the field`);
        button.addEventListener("click", () => sendMiniAlt(number, button));
        return button;
      })
    );
  }
  if (!numbers.length || miniEls.altField.options.length) return;
  const fields = Object.keys(await eel.loadFields()()).sort();
  if (request !== miniSettingsVersion) return;
  const preferred = String(settings.tad_alt_default_field || "pine tree");
  miniEls.altField.replaceChildren(...fields.map((field) => new Option(titleCase(field), field)));
  miniEls.altField.value = fields.includes(preferred) ? preferred : fields[0];
}

async function sendMiniAlt(number, button) {
  button.disabled = true;
  try {
    const startedAt = Date.now() / 1000;
    const result = await eel.sendTadAltToField(number, miniEls.altField.value)();
    if (result.ok) {
      miniPendingAlts[number] = { at: startedAt };
      miniEls.altStatus.textContent = `Sending Alt ${number} to ${titleCase(miniEls.altField.value)}…`;
      scheduleMiniPoll(MINI_POLL_ACTIVE_MS);
    } else {
      miniEls.altStatus.textContent = result.message;
    }
  } catch (error) {
    miniEls.altStatus.textContent = `Could not send Alt ${number}.`;
  } finally {
    button.disabled = false;
  }
}

let miniSettingsVersion = 0;
async function loadMiniSettings(force = false) {
  if (miniSettingsInFlight && !force) return;
  const request = ++miniSettingsVersion;
  miniSettingsInFlight = true;
  try {
    const settings = await eel.loadAllSettings()();
    if (request !== miniSettingsVersion) return;
    miniKeys = {
      start: settings.start_keybind || "",
      pause: settings.pause_keybind || "",
      stop: settings.stop_keybind || "",
      hotbar: settings.hotbar_buff_start_keybind || "",
    };
    miniMode = MINI_MODE_LABELS[settings.macro_mode] || "";
    // This window may not share the main window's storage, so take the look from the settings
    const colors = { ...CUSTOM_THEME_COLORS };
    for (const id of Object.keys(colors)) {
      if (HEX_COLOR.test(settings[id])) colors[id] = normalizeHex(settings[id]);
    }
    setCustomColors(colors);
    applyTheme(settings.gui_theme);
    applyFont(settings.gui_font);
    await loadMiniAlts(settings, request);
  } finally {
    if (request === miniSettingsVersion) miniSettingsInFlight = false;
  }
}

function showMiniMessage(text) {
  miniEls.message.textContent = text || "";
}

async function runAction(action) {
  showMiniMessage("");
  const result = await action();
  if (result && result.ok === false) showMiniMessage(result.message);
  await refreshMini(true);
  scheduleMiniPoll(MINI_POLL_ACTIVE_MS);
}

miniEls.run.addEventListener("click", () => {
  if (miniRunState !== 3) {
    miniEls.run.disabled = true;
    return runAction(() => eel.stop()());
  }
  return runAction(() => eel.start()());
});
miniEls.pause.addEventListener("click", () =>
  runAction(() => (miniRunState === 6 ? eel.resume()() : eel.pause()()))
);
miniEls.hotbar.addEventListener("click", () =>
  runAction(() =>
    miniHotbarState === "running" || miniHotbarState === "paused"
      ? eel.stopHotbarBuffTool()()
      : eel.startHotbarBuffTool()()
  )
);
miniEls.hotbarPause.addEventListener("click", () => runAction(() => eel.toggleHotbarBuffPause()()));

miniEls.onTop.addEventListener("change", () => eel.setMiniWindowOnTop(miniEls.onTop.checked));
miniEls.full.addEventListener("click", () => eel.openFullWindow());

// gui.closeWindow() asks every page to close when the macro quits
eel.expose(closeWindow);
function closeWindow() {
  window.open(location, "_self").close();
}

// Keep the window as tall as what is showing
let miniFitHeight = 0;
function fitMiniToContent() {
  const height = Math.ceil(document.querySelector(".mini-panel").getBoundingClientRect().height);
  // a taller window the user chose is left alone; one that cuts the page off is grown
  if (height !== miniFitHeight || window.innerHeight < height) {
    miniFitHeight = height;
    eel.fitMiniWindow(height, window.innerHeight);
  }
}
new ResizeObserver(fitMiniToContent).observe(document.querySelector(".mini-panel"));
window.addEventListener("resize", fitMiniToContent);

const reloadMiniSettings = () => loadMiniSettings().catch(() => {});
if (!document.hidden) reloadMiniSettings();
pollMiniTick();
// The mode, keybinds, alts or theme may have changed in the main window
setInterval(() => {
  if (!document.hidden) reloadMiniSettings();
}, 10000);
function refreshMiniWindow() {
  if (document.hidden) return;
  loadMiniSettings(true).catch(() => {});
  refreshMini(true);
  scheduleMiniPoll(MINI_POLL_ACTIVE_MS);
}

document.addEventListener("visibilitychange", refreshMiniWindow);
window.addEventListener("focus", refreshMiniWindow);
