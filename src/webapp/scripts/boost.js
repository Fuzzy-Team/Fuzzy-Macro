/*
=============================================
Boost Tracker window (boost.html)
=============================================
Shows what modules/submacros/boostTracker.py reads from the buff bar, once a second.
*/

const boostEls = {
  state: document.getElementById("boost-state"),
  note: document.getElementById("boost-note"),
  list: document.getElementById("boost-list"),
  onTop: document.getElementById("boost-on-top"),
  run: document.getElementById("boost-run"),
  full: document.getElementById("boost-full"),
};
const BOOST_TITLES = {
  off: "Tracker is off",
  starting: "Starting…",
  reading: "Reading buffs",
  unreadable: "Can't read buffs",
};
let boostIcons = null;
let boostRunning = false;

function boostTime(seconds) {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const rest = String(seconds % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

function boostRow(buff) {
  const row = document.createElement("li");
  row.className = "boost-row";
  const icon = document.createElement("img");
  icon.src = buff.icon || boostIcons[buff.key];
  icon.alt = "";
  const name = document.createElement("span");
  name.className = "boost-name";
  name.textContent = buff.name;
  const stacks = document.createElement("span");
  stacks.className = "boost-stacks";
  // a count the reader couldn't settle shows as unknown, never as a guess
  stacks.textContent = buff.stacked ? (buff.stacks === null ? "x?" : `x${buff.stacks}`) : "";
  const time = document.createElement("span");
  time.className = "boost-time";
  time.title = "Time since the tracker first saw it";
  time.textContent = boostTime(buff.seconds);
  row.append(icon, name, stacks, time);
  return row;
}

function renderBoost(status) {
  document.body.dataset.boostState = status.state;
  boostRunning = status.running;
  // only when it changes, so a screen reader isn't told every second
  if (boostEls.state.textContent !== BOOST_TITLES[status.state]) boostEls.state.textContent = BOOST_TITLES[status.state];

  let note = "";
  if (status.state === "unreadable") note = status.reason;
  else if (status.state === "off") note = status.reason || "Press Start to read your boosts.";
  else if (status.state === "reading" && !status.buffs.length) note = "None of the tracked boosts are up.";
  boostEls.note.textContent = note;
  boostEls.note.hidden = !note;
  // Safari on macOS 10.12 and 10.13 can only append
  boostEls.list.textContent = "";
  boostEls.list.append(...status.buffs.map(boostRow));

  boostEls.onTop.checked = status.onTop;
  boostEls.onTop.parentElement.title = status.macroRunning ? "Not on top while the macro runs" : "";
  boostEls.run.textContent = status.running ? "Stop" : "Start";
  boostEls.run.disabled = false;
}

async function pollBoost() {
  try {
    boostIcons = boostIcons || (await eel.getBoostTrackerIcons()());
    renderBoost(await eel.getBoostTracker()());
  } catch (error) {
    boostEls.state.textContent = "Not connected";
    boostEls.list.textContent = "";
    boostEls.run.disabled = true;
  }
  setTimeout(pollBoost, 1000);
}

async function loadBoostTheme() {
  const settings = await eel.loadAllSettings()();
  const colors = { ...CUSTOM_THEME_COLORS };
  for (const id of Object.keys(colors)) {
    if (HEX_COLOR.test(settings[id])) colors[id] = normalizeHex(settings[id]);
  }
  setCustomColors(colors);
  applyTheme(settings.gui_theme);
  applyFont(settings.gui_font);
}

boostEls.run.addEventListener("click", () => {
  boostEls.run.disabled = true;
  if (boostRunning) eel.stopBoostTracker()();
  else eel.startBoostTracker()();
});
boostEls.onTop.addEventListener("change", () => eel.setBoostWindowOnTop(boostEls.onTop.checked));

// closing the main window leaves this one running, so it needs a way back
boostEls.full.addEventListener("click", () => eel.openFullWindow());

// gui.closeWindow() asks every page to close when the macro quits
eel.expose(closeWindow);
function closeWindow() {
  window.open(location, "_self").close();
}

loadBoostTheme().catch(() => {});
pollBoost();
