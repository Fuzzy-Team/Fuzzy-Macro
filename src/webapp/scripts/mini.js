/*
=============================================
Mini Window (mini.html)
=============================================
A small window with the run state, the current task and the run buttons.
gui.py opens it (Config > Other > Mini Window, or Hide on Run) and keeps it on top.
*/

const miniEls = {
  dot: document.getElementById("mini-dot"),
  state: document.getElementById("mini-state"),
  task: document.getElementById("mini-task"),
  main: document.getElementById("mini-main-btn"),
  stop: document.getElementById("mini-stop-btn"),
  message: document.getElementById("mini-message"),
  onTop: document.getElementById("mini-on-top"),
  full: document.getElementById("mini-full-btn"),
};
let miniKeys = { start: "F1", pause: "F2", stop: "F3" };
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
let miniRunState = null;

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

  const busy = state === 0 || state === 1 || state === 4;
  if (state === 2) miniEls.main.textContent = `Pause [${miniKeys.pause}]`;
  else if (state === 6) miniEls.main.textContent = `Unpause [${miniKeys.pause}]`;
  else miniEls.main.textContent = `Start [${miniKeys.start}]`;
  miniEls.main.disabled = busy;
  miniEls.stop.textContent = `Stop [${miniKeys.stop}]`;
  miniEls.stop.disabled = state === 3 || state === 0;
}

async function refreshMini() {
  try {
    renderMini(await eel.getMiniStatus()());
  } catch (error) {
    miniEls.state.textContent = "Not connected";
  }
}

async function loadMiniSettings() {
  const settings = await eel.loadAllSettings()();
  miniKeys = {
    start: settings.start_keybind || "F1",
    pause: settings.pause_keybind || "F2",
    stop: settings.stop_keybind || "F3",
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
}

function showMiniMessage(text) {
  miniEls.message.textContent = text || "";
}

miniEls.main.addEventListener("click", async () => {
  showMiniMessage("");
  if (miniRunState === 2) {
    await eel.pause()();
  } else if (miniRunState === 6) {
    await eel.resume()();
  } else {
    const result = await eel.start()();
    if (result && result.ok === false) showMiniMessage(result.message);
  }
  refreshMini();
});

miniEls.stop.addEventListener("click", async () => {
  showMiniMessage("");
  miniEls.stop.disabled = true;
  await eel.stop()();
  refreshMini();
});

miniEls.onTop.addEventListener("change", () => eel.setMiniWindowOnTop(miniEls.onTop.checked));
miniEls.full.addEventListener("click", () => eel.openFullWindow());

// gui.closeWindow() asks every page to close when the macro quits
eel.expose(closeWindow);
function closeWindow() {
  window.open(location, "_self").close();
}

const reloadMiniSettings = () => loadMiniSettings().catch(() => {});
reloadMiniSettings();
refreshMini();
setInterval(refreshMini, 1000);
// The mode, keybinds or theme may have changed in the main window
setInterval(reloadMiniSettings, 10000);
window.addEventListener("focus", reloadMiniSettings);
