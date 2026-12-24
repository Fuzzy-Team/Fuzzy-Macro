/*
=============================================
Gather Tab
=============================================
*/
var fieldNo = 1;
const gatherFieldProperties = [
  "shift_lock",
  "field_drift_compensation",
  "shape",
  "size",
  "width",
  "alignment",
  "repetitions",
  "invert_lr",
  "invert_fb",
  "turn",
  "turn_times",
  "camera_tilt",
  "camera_zoom",
  "mins",
  "backpack",
  "infinite_gather",
  "return",
  "use_whirlwig_fallback",
  "start_location",
  "distance",
  "sprinkler_offset_x",
  "sprinkler_offset_y",
  "goo",
  "goo_interval",
  "pine_dupe_detection",
];
let gatherPatternMetadata = {};
let activeGatherFieldData = {};
let activeGatherPattern = "";

function normalizeGatherFieldData(fieldData) {
  return {
    ...(fieldData && typeof fieldData === "object" ? fieldData : {}),
    infinite_gather: Boolean(fieldData?.infinite_gather),
  };
}

function getGatherPatternPresets(fieldData) {
  if (
    !fieldData ||
    typeof fieldData.pattern_presets !== "object" ||
    Array.isArray(fieldData.pattern_presets)
  ) {
    return {};
  }
  return fieldData.pattern_presets;
}

function getGatherFieldDataFromInputs() {
  const fieldData = generateSettingObject(gatherFieldProperties);
  fieldData.pattern_presets = getGatherPatternPresets(activeGatherFieldData);
  return fieldData;
}

function rememberGatherPatternPreset(fieldData, pattern) {
  if (!pattern) return fieldData;
  const presets = getGatherPatternPresets(fieldData);
  presets[pattern] = { ...fieldData, shape: pattern };
  delete presets[pattern].pattern_presets;
  fieldData.pattern_presets = presets;
  return fieldData;
}

const DEFAULT_AI_PATTERN_GATHER_SETTINGS = {
  start_location: "center",
  distance: 1,
  size: "m",
  width: 5,
  shift_lock: false,
  field_drift_compensation: true,
  invert_lr: false,
  invert_fb: false,
  turn: "none",
};

const DEFAULT_FUZZY_AI_GATHER_PATTERN_PRESET = {
  ...DEFAULT_AI_PATTERN_GATHER_SETTINGS,
  shape: "fuzzy_ai_gather",
};

const DEFAULT_BLOOMS_AI_PATTERN_PRESET = {
  ...DEFAULT_AI_PATTERN_GATHER_SETTINGS,
  shape: "blooms_ai",
};

const DEFAULT_AI_PATTERN_PRESETS = {
  fuzzy_ai_gather: DEFAULT_FUZZY_AI_GATHER_PATTERN_PRESET,
  blooms_ai: DEFAULT_BLOOMS_AI_PATTERN_PRESET,
};

function applyDefaultAIPatternPreset(fieldData, pattern) {
  const defaults = DEFAULT_AI_PATTERN_PRESETS[pattern];
  if (!defaults) return fieldData;
  return {
    ...fieldData,
    ...defaults,
    shape: pattern,
  };
}

function setActiveGatherFieldData(fieldData) {
  activeGatherFieldData = normalizeGatherFieldData(fieldData);
  activeGatherPattern = activeGatherFieldData.shape || "";
}
const fuzzyAITokenNames = [
  "Activated Target",
  "Baby Love",
  "Beamstorm",
  "Beesmas Cheer Token",
  "Black Bear Morph",
  "Bloom",
  "Blue Bomb Sync",
  "Blue Boost",
  "Blueberry",
  "Bomb",
  "Brown Bear Morph",
  "Coconut",
  "ComboCoconut",
  "Duped Baby Love",
  "Duped Beamstorm",
  "Duped Beesmas Cheer Token",
  "Duped Black Bear Morph",
  "Duped Blue Bomb Sync",
  "Duped Blue Boost",
  "Duped Blueberry",
  "Duped Bomb",
  "Duped Brown Bear Morph",
  "Duped Festive Blessing Token",
  "Duped Festive Gift Token",
  "Duped Festive Mark Token",
  "Duped Fetch",
  "Duped Flame Fuel",
  "Duped Focus",
  "Duped Fuzz Bombs Token",
  "Duped Glitch Token",
  "Duped Glob",
  "Duped Gumdrop Barrage",
  "Duped Haste",
  "Duped Honey Mark Token",
  "Duped Honey Token",
  "Duped Impale",
  "Duped Inferno Token",
  "Duped Inflate Balloons",
  "Duped Inspire Token",
  "Duped Jelly Bean",
  "Duped Map Corruption",
  "Duped Mark Surge Token",
  "Duped Melody",
  "Duped Mind Hack",
  "Duped Mother Bear Morph",
  "Duped Panda Bear Morph",
  "Duped Pineapple",
  "Duped Polar Bear Morph",
  "Duped Pollen Haze",
  "Duped Pollen Mark Token",
  "Duped Pulse",
  "Duped Puppy Love",
  "Duped Rage Token",
  "Duped Rain Cloud",
  "Duped Red Bomb Sync",
  "Duped Red Boost",
  "Duped Science Bear Morph",
  "Duped Scratch",
  "Duped Snowflake",
  "Duped Snowglobe Shake",
  "Duped Strawberry",
  "Duped Summon Frog Token",
  "Duped Sunflower Seed",
  "Duped Surprise Party",
  "Duped Tabby Love",
  "Duped Target Practice Token",
  "Duped Token Link",
  "Duped Tornado",
  "Duped Treat",
  "Duped Triangulate Token",
  "Duped White Boost",
  "Falling Star",
  "Festive Blessing Token",
  "Festive Gift Token",
  "Festive Mark Station",
  "Festive Mark Token",
  "Fetch",
  "Flame Fuel",
  "Focus",
  "Fully Collected Target",
  "Fuzz Bombs Token",
  "Glitch Token",
  "Glob",
  "Gumdrop Barrage",
  "Haste",
  "Honey Mark Station",
  "Honey Mark Token",
  "Honey Token",
  "Impale",
  "Inferno Token",
  "Inflate Balloons",
  "Inspire Token",
  "Jelly Bean",
  "Map Corruption",
  "Mark Surge Token",
  "Melody",
  "Mind Hack",
  "Mother Bear Morph",
  "Panda Bear Morph",
  "Pineapple",
  "Polar Bear Morph",
  "Pollen Haze",
  "Pollen Mark Station",
  "Pollen Mark Token",
  "Precise Mark Station",
  "Precise Mark Target",
  "Pulse",
  "Puppy Love",
  "Rage Token",
  "Rain Cloud",
  "Red Bomb Sync",
  "Red Boost",
  "Science Bear Morph",
  "Scratch",
  "Smiley",
  "Snowflake",
  "Snowglobe Shake",
  "Strawberry",
  "Summon Frog Token",
  "Sunflower Seed",
  "Surprise Party",
  "Tabby Love",
  "Target Practice Token",
  "TennisBall",
  "Token Link",
  "Tornado",
  "Treat",
  "Triangulate Token",
  "Unactivated Target",
  "White Boost",
];

const fuzzyAICommonIgnoredTokens = fuzzyAITokenNames.filter((token) =>
  token.startsWith("Duped ")
).concat(["Bloom", "Honey Token", "Blueberry"]);

function parseFuzzyAITokenList(value) {
  if (!value) return [];
  return value
    .split(",")
    .map((token) => token.trim())
    .filter(Boolean);
}

function getFuzzyAITokenState(ranking) {
  const preferred = parseFuzzyAITokenList(ranking?.preferred_tokens);
  const ignored = new Set(parseFuzzyAITokenList(ranking?.ignored_tokens));
  const tokenNames = fuzzyAITokenNames.filter((token) => !NOT_TOKENS.includes(token));
  const ordered = [];
  preferred.forEach((token) => {
    if (tokenNames.includes(token) && !ordered.includes(token)) {
      ordered.push(token);
    }
  });
  tokenNames.forEach((token) => {
    if (!ordered.includes(token)) ordered.push(token);
  });
  return ordered.map((token) => ({
    name: token,
    enabled: !ignored.has(token),
  }));
}

// each hive colour has its own order; edits are kept here until Save or Cancel
let fuzzyAITokenDrafts = {};
let fuzzyAITokenOwner = null;
let fuzzyAITokenRenderSeq = 0;
let fuzzyAITokenPending = null;

function setFuzzyAITokenPending(pending) {
  fuzzyAITokenPending = pending;
  const list = document.getElementById("fuzzy-ai-token-list");
  const dialog = list?.closest(".token-dialog");
  if (dialog) dialog.inert = pending === "saving";
  if (list) list.inert = Boolean(pending);
  for (const action of ["save", "select-all", "select-none"]) {
    const button = document.getElementById(`${action}-fuzzy-ai-tokens-button`);
    if (button) button.disabled = Boolean(pending);
  }
}

async function showFuzzyAITokenColor(color) {
  if (fuzzyAITokenPending === "saving") return;
  const seq = ++fuzzyAITokenRenderSeq;
  const opening = color === undefined;
  setFuzzyAITokenPending("loading");
  try {
    if (opening) {
      const fieldName = getSelectedGatherField();
      if (!fieldName) return;
      fuzzyAITokenOwner = { fieldName };
      const settings = await loadAITokenSettings(fuzzyAITokenOwner);
      if (seq !== fuzzyAITokenRenderSeq) return;
      color = settings.ai_token_hive_color;
    }
    if (!fuzzyAITokenOwner) return;
    return await renderFuzzyAITokenColor(color, seq);
  } catch (error) {
    if (seq !== fuzzyAITokenRenderSeq) return;
    if (opening) fuzzyAITokenOwner = null;
    console.error("Failed to load token settings:", error);
    if (opening) alert("Could not load the saved token settings. Please try opening the token list again.");
  } finally {
    if (seq === fuzzyAITokenRenderSeq) setFuzzyAITokenPending(null);
  }
}

async function renderFuzzyAITokenColor(color, seq) {
  const list = document.getElementById("fuzzy-ai-token-list");
  if (!list) return;
  const hive = HIVE_NAMES[color] ? color : "all";
  const shown = fuzzyAITokenDrafts[list.dataset.hive];
  if (shown) shown.tokens = readTokenRows(list);

  // clicking the colour that is already picked goes back to its preset
  const reset = hive !== "all" && hive === list.dataset.hive;
  const draft = fuzzyAITokenDrafts[hive];
  const { fieldName } = fuzzyAITokenOwner;
  const preset = reset ? await eel.getFuzzyAITokenPreset(hive)() : null;
  const ranking = !reset && !draft && fieldName
    ? await eel.loadFuzzyAITokenRanking(fieldName, hive)()
    : null;
  if (seq !== fuzzyAITokenRenderSeq) return;
  const rendered = await renderTokenRows(
    list,
    "fuzzy",
    reset ? getFuzzyAITokenState(preset) : draft ? draft.tokens : getFuzzyAITokenState(ranking),
    { ...TOKEN_GROUPS, ...LOOT_GROUP },
    hive,
    () => seq !== fuzzyAITokenRenderSeq
  );
  if (!rendered || seq !== fuzzyAITokenRenderSeq) return;
  const tokens = readTokenRows(list);
  if (!draft) {
    fuzzyAITokenDrafts[hive] = { tokens, saved: JSON.stringify(tokens) };
  } else if (reset) {
    draft.tokens = tokens;
  }
  return seq;
}

function getFuzzyAITokenDragAfterElement(container, y) {
  const rows = Array.from(
    container.querySelectorAll(".fuzzy-ai-token-row:not(.dragging):not([hidden])")
  );

  return rows.reduce(
    (closest, row) => {
      const box = row.getBoundingClientRect();
      const offset = y - box.top - box.height / 2;
      if (offset < 0 && offset > closest.offset) {
        return { offset, element: row };
      }
      return closest;
    },
    { offset: Number.NEGATIVE_INFINITY, element: null }
  ).element;
}

function renderFuzzyAITokenListFromRows() {
  updateTokenList(document.getElementById("fuzzy-ai-token-list"));
}

async function saveFuzzyAITokenPopup() {
  if (fuzzyAITokenPending || !fuzzyAITokenOwner?.profile) return;
  const list = document.getElementById("fuzzy-ai-token-list");
  const currentHive = list?.dataset.hive;
  if (!currentHive) return;
  if (fuzzyAITokenOwner.fieldName !== getSelectedGatherField()) {
    closeFuzzyAITokenPopup();
    alert("The gather field changed. Reopen the token list for the selected field before saving.");
    return;
  }
  if (fuzzyAITokenDrafts[currentHive]) {
    fuzzyAITokenDrafts[currentHive].tokens = readTokenRows(list);
  }

  setFuzzyAITokenPending("saving");
  try {
    await saveFuzzyAITokenDrafts(fuzzyAITokenOwner, currentHive);
  } catch (error) {
    console.error("Failed to save token settings:", error);
    alert(`Token settings were not saved: ${error?.errorText || error}`);
    return;
  } finally {
    setFuzzyAITokenPending(null);
  }
  if (fuzzyAITokenOwner) closeFuzzyAITokenPopup();
}

async function saveFuzzyAITokenDrafts({ fieldName, profile }, currentHive) {
  // only changed orders are saved, so an untouched colour stays on its preset
  for (const [hive, draft] of Object.entries(fuzzyAITokenDrafts)) {
    const { tokens, saved } = draft;
    const snapshot = JSON.stringify(tokens);
    if (snapshot === saved) continue;
    const names = (enabled) => tokens.filter((token) => token.enabled === enabled).map((token) => token.name).join(",");
    await eel.saveFuzzyAITokenRanking(fieldName, {
      preferred_tokens: names(true),
      ignored_tokens: names(false),
    }, hive)();
    // A later write can fail and leave the popup open for another edit.
    draft.saved = snapshot;
  }
  await eel.saveDictProfileSettings({ ai_token_hive_color: currentHive }, profile)();
}

async function openFuzzyAITokenPopup() {
  if (fuzzyAITokenPending === "saving") return;
  const list = document.getElementById("fuzzy-ai-token-list");
  if (!list) return;
  fuzzyAITokenOwner = null;
  fuzzyAITokenDrafts = {};
  delete list.dataset.hive;
  list.switchHive = showFuzzyAITokenColor;
  const openSeq = await showFuzzyAITokenColor();
  if (openSeq !== fuzzyAITokenRenderSeq) return;
  const modal = document.getElementById("fuzzy-ai-token-modal");
  if (modal) modal.style.display = "flex";
}

function closeFuzzyAITokenPopup(profileChanged = false) {
  const saving = fuzzyAITokenPending === "saving";
  if (saving && !profileChanged) return;
  fuzzyAITokenRenderSeq++;
  fuzzyAITokenOwner = null;
  fuzzyAITokenDrafts = {};
  // A profile switch hides the old dialog, but its save still owns the lock.
  if (!saving) setFuzzyAITokenPending(null);
  hideTokenGroup();
  const modal = document.getElementById("fuzzy-ai-token-modal");
  if (modal) modal.style.display = "none";
}

function getSelectedGatherPattern() {
  const shapeDropdown = document.getElementById("shape");
  if (!shapeDropdown) return "";
  return getDropdownValue(shapeDropdown);
}

let gatherPatterns = [];
let hiddenGatherPatterns = [];
let showDisabledGatherPatterns = false;

async function loadGatherPatterns() {
  gatherPatterns = await eel.getPatterns()();
  const settings = await loadAllSettings();
  hiddenGatherPatterns = settings.hidden_patterns || [];
  showDisabledGatherPatterns = Boolean(settings.show_disabled_patterns);
  gatherPatternMetadata = {};
  gatherPatterns.forEach((pattern) => {
    gatherPatternMetadata[pattern.value || pattern.name || pattern] = pattern;
  });
}

// Hidden patterns (Config > App Settings > Appearance) are left out, except the one the field already uses.
// So are patterns made for other fields, unless Show Disabled Patterns is on, which also lets them run here.
function showGatherPatternOptions(currentShape) {
  const current = String(currentShape || "").toLowerCase();
  const isHidden = (pattern) =>
    hiddenGatherPatterns.includes(pattern.value.toLowerCase()) && pattern.value.toLowerCase() !== current;
  const field = String(getSelectedGatherField()).toLowerCase().replaceAll("_", " ");
  const supportsField = (pattern) =>
    showDisabledGatherPatterns || pattern.supported_fields == null || pattern.supported_fields.includes(field);
  setDropdownData("shape", gatherPatterns
    .filter((pattern) => !isHidden(pattern) &&
      (supportsField(pattern) || pattern.value.toLowerCase() === current))
    .map((pattern) => supportsField(pattern) ? pattern : {
      ...pattern,
      label: `${pattern.label || pattern.name} (unavailable here; uses e_lol)`,
    }));
}

function getSelectedGatherField() {
  const fieldDropdown = document.getElementById("field");
  if (!fieldDropdown) return "";
  return getDropdownValue(fieldDropdown);
}

function updateInfiniteGatherUI() {
  const infiniteGather = document.getElementById("infinite_gather")?.checked || false;
  ["mins", "backpack"].forEach((id) => {
    const input = document.getElementById(id);
    if (!input) return;
    input.disabled = infiniteGather;
    input.style.opacity = infiniteGather ? "0.45" : "";
    input.style.cursor = infiniteGather ? "not-allowed" : "";
  });
}

//settings rows are flex forms, so they hide with display none and show with flex
function showGatherRow(id, show) {
  const row = document.getElementById(id)?.closest("form");
  if (row) row.style.display = show ? "flex" : "none";
}

//rows for gather controls the selected pattern doesn't read are hidden; null controls means the macro can't tell, so all show
function updateGatherPatternControls(pattern) {
  const controls = gatherPatternMetadata[pattern]?.controls;
  ["size", "width", "alignment", "repetitions"].forEach((id) => showGatherRow(id, controls == null || controls.includes(id)));
  //AI patterns set up their own camera
  const aiPattern = Boolean(DEFAULT_AI_PATTERN_PRESETS[pattern]);
  ["camera_tilt", "camera_zoom"].forEach((id) => showGatherRow(id, !aiPattern));
}

function updateGatherPatternUI() {
  const pattern = getSelectedGatherPattern();
  const field = getSelectedGatherField();
  updateGatherPatternControls(pattern);
  const fuzzySection = document.getElementById("fuzzy-ai-gather-section");
  const description = document.getElementById("gather-pattern-metadata");
  const isFuzzyAI = pattern === "fuzzy_ai_gather";
  const isHiveHubGather = pattern === "hive_hub" || field === "hive hub";

  if (fuzzySection) {
    fuzzySection.style.display = isFuzzyAI ? "block" : "none";
  }
  const pineDupeSection = document.getElementById("pine-dupe-section");
  if (pineDupeSection) {
    pineDupeSection.style.display = pattern === "pine_dupe" ? "block" : "none";
  }
  if (description) {
    description.innerText = isHiveHubGather
      ? "Notice: Do NOT start the macro in Hive Hub, it will travel there automatically."
      : "";
    description.style.display = isHiveHubGather ? "block" : "none";
  }
  updateInfiniteGatherUI();
  refreshGatherPreview();
}

/*
Field preview: the field with its walls, the sprinklers and the pattern's path, in studs from the
field center (x right, y up, as the camera faces on landing). The macro works out the field and the pattern's
moves; the camera turn, the walls and the drag are applied here so the map can follow the pointer.
*/
let gatherPreview = null;
let gatherPreviewTimer = null;
let gatherPreviewRequest = 0;
let gatherPreviewDrag = null;
const GATHER_PREVIEW_STEP = 0.5; //flowers per arrow key press and drag snap
const GATHER_PREVIEW_TILE = 4; //studs per flower tile on the map
const GATHER_PREVIEW_KNOB = 40; //pixels from the character to the facing knob
const GATHER_PREVIEW_WALL = 5; //studs thick the walls are drawn
const GATHER_PREVIEW_LOOPS = 30; //loops to try before calling a path one that never settles
const GATHER_PREVIEW_DRIFT_LOOPS = 5; //loops drawn of a path that never settles
const GATHER_PREVIEW_COMPASS = 30; //pixels from the compass's center to its rim
const GATHER_PREVIEW_COLORS = {
  ground: "#2c4a2b", groundDark: "#264126", soil: "#1f3a20",
  tile: "#3d8a42", tileAlt: "#388140", walked: "#24542b", walkedAlt: "#215028",
  white: "#f3f5ec", red: "#ea4b35", blue: "#4a6df0", pollen: "#ffd24a",
  wall: "#2f6fe0",
  path: "#ffd24a", later: "rgba(255, 210, 74, 0.5)", casing: "rgba(12, 28, 14, 0.75)", sprinkler: "#62dcea",
  shirt: "#f3f5ec", hair: "#4a3527", pack: "#b9452f", outline: "#14240f",
};

function gatherPreviewOpen() {
  return Boolean(document.getElementById("gather-preview")?.open);
}

function refreshGatherPreview() {
  clearTimeout(gatherPreviewTimer);
  //the pattern only runs while the map is showing
  if (!gatherPreviewOpen()) return;
  gatherPreviewTimer = setTimeout(async () => {
    const request = ++gatherPreviewRequest;
    let preview;
    try {
      preview = await eel.getGatherPreview(getSelectedGatherField(), getGatherFieldDataFromInputs())();
    } catch (error) {
      preview = { map: null, note: `The preview could not load: ${error?.errorText || error}` };
    }
    //a newer request is on its way
    if (request !== gatherPreviewRequest || gatherPreviewDrag) return;
    gatherPreview = preview;
    drawGatherPreview();
  }, 150);
}

function gatherPreviewOffset() {
  return ["sprinkler_offset_x", "sprinkler_offset_y"].map((id) => Number(document.getElementById(id)?.value) || 0);
}

//eighth turns of the camera from how it faces on landing, left positive
function gatherPreviewTurns() {
  const [turn, times] = ["turn", "turn_times"].map((id) => getDropdownValue(document.getElementById(id)));
  return (Number(times) || 0) * ({ left: 1, right: -1 }[turn] || 0);
}

function gatherPreviewStartLocation(preview) {
  //the start location before the sprinkler offset
  const [ox, oy] = gatherPreviewOffset();
  return [preview.start[0] - ox * preview.studsPerFlower, preview.start[1] - oy * preview.studsPerFlower];
}

function gatherPreviewRange(values) {
  let min = values[0], max = values[0];
  for (let i = 1; i < values.length; i++) {
    if (values[i] < min) min = values[i];
    if (values[i] > max) max = values[i];
  }
  return [min, max];
}

//mirrors field_layout.sprinklerSpots in studs so dragged spacing stays clamped inside the field
function gatherPreviewClampedSprinklers(count, spacing, half, start) {
  const [halfRight, halfUp] = half;
  let [rows, cols] = { 2: [2, 1], 3: [3, 1], 4: [2, 2] }[count] || [1, 1];
  if (halfRight > halfUp) [rows, cols] = [cols, rows];
  const ups = Array.from({ length: rows }, (_, i) => Math.max(-halfUp, Math.min(halfUp, start[1] + (i - (rows - 1) / 2) * spacing)));
  const rights = Array.from({ length: cols }, (_, i) => Math.max(-halfRight, Math.min(halfRight, start[0] + (i - (cols - 1) / 2) * spacing)));
  const remaining = [];
  for (const up of ups) for (const right of rights) remaining.push([right, up]);
  const ordered = [];
  let here = start;
  while (remaining.length) {
    let bestIdx = 0;
    let bestDist = Math.abs(remaining[0][0] - here[0]) + Math.abs(remaining[0][1] - here[1]);
    for (let i = 1; i < remaining.length; i++) {
      const dist = Math.abs(remaining[i][0] - here[0]) + Math.abs(remaining[i][1] - here[1]);
      if (dist < bestDist) { bestDist = dist; bestIdx = i; }
    }
    here = remaining.splice(bestIdx, 1)[0];
    ordered.push(here);
  }
  return ordered;
}

//how far the player can walk each way, in studs from the field center
function gatherPreviewBounds({ width, height, walls }) {
  const limit = (side, half) => (side in walls ? half + walls[side] : Infinity);
  return { minX: -limit("left", width / 2), maxX: limit("right", width / 2), minY: -limit("bottom", height / 2), maxY: limit("top", height / 2) };
}

function gatherPreviewSolidAt(x, y, solids) {
  return solids.find(([left, bottom, right, top]) => x > left && x < right && y > bottom && y < top);
}

//the nearest place the player can stand
function gatherPreviewInside([x, y], map) {
  const { minX, maxX, minY, maxY } = gatherPreviewBounds(map);
  const here = [Math.max(minX, Math.min(maxX, x)), Math.max(minY, Math.min(maxY, y))];
  const solid = gatherPreviewSolidAt(...here, map.solids);
  if (!solid) return here;
  const [left, bottom, right, top] = solid;
  return [[left, here[1]], [right, here[1]], [here[0], bottom], [here[0], top]]
    .filter(([px, py]) => px >= minX && px <= maxX && py >= minY && py <= maxY)
    .sort((p, q) => Math.hypot(p[0] - here[0], p[1] - here[1]) - Math.hypot(q[0] - here[0], q[1] - here[1]))[0];
}

//one loop of the pattern from here, turned with the camera. The player slides along a wall instead of passing it
function gatherPreviewLoop(path, here, map) {
  const { minX, maxX, minY, maxY } = gatherPreviewBounds(map);
  const angle = gatherPreviewTurns() * Math.PI / 4, cos = Math.cos(angle), sin = Math.sin(angle);
  let [x, y] = here;
  const points = [here];
  let blocked = false;
  for (let i = 1; i < path.length; i++) {
    const mx = path[i][0] - path[i - 1][0], my = path[i][1] - path[i - 1][1];
    const dx = mx * cos - my * sin, dy = mx * sin + my * cos;
    //half a stud at a time, adding a point wherever a wall bends the move
    const steps = Math.ceil(Math.hypot(dx, dy) * 2);
    let sliding = null;
    for (let k = 0; k < steps; k++) {
      let nx = Math.max(minX, Math.min(maxX, x + dx / steps));
      if (gatherPreviewSolidAt(nx, y, map.solids)) nx = x;
      let ny = Math.max(minY, Math.min(maxY, y + dy / steps));
      if (gatherPreviewSolidAt(nx, ny, map.solids)) ny = y;
      const stopped = [Math.abs(nx - x - dx / steps) > 1e-6, Math.abs(ny - y - dy / steps) > 1e-6];
      if (sliding && (stopped[0] !== sliding[0] || stopped[1] !== sliding[1])) points.push([x, y]);
      if (stopped[0] || stopped[1]) blocked = true;
      sliding = stopped;
      x = nx;
      y = ny;
    }
    points.push([x, y]);
  }
  return { points, blocked };
}

//the gather repeats the pattern from wherever the last loop ended, so a path that ends off its start moves over until a wall lines
//it up. Returns the first loop, the later loops worth drawing, and how far a path that never lines up moves each loop
function gatherPreviewWalk(preview) {
  const first = gatherPreviewLoop(preview.path, gatherPreviewInside(preview.start, preview.map), preview.map);
  const result = { ...first, later: [], drift: null };
  if (preview.driftCompensation || !preview.path.length) return result;
  const loops = [first];
  const ends = (points) => [points[0], points[points.length - 1]];
  const moved = ([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1]);
  while (loops.length < GATHER_PREVIEW_LOOPS) {
    const last = loops[loops.length - 1].points;
    if (moved(ends(last)) < 0.5) break;
    loops.push(gatherPreviewLoop(preview.path, last[last.length - 1], preview.map));
  }
  const last = loops[loops.length - 1];
  const [from, to] = ends(last.points);
  if (moved([from, to]) >= 0.5) {
    result.drift = [to[0] - from[0], to[1] - from[1]];
    result.later = loops.slice(1, GATHER_PREVIEW_DRIFT_LOOPS);
  } else if (loops.length > 1) {
    result.later = [last];
  }
  result.blocked = [first, ...result.later].some((loop) => loop.blocked);
  result.later = result.later.map((loop) => loop.points);
  return result;
}

//screen transform fitting the field and its walls. The path can run off the map, so the map keeps its size while settings change
function gatherPreviewLayout(canvas, preview) {
  const { width: fieldWidth, height: fieldHeight, walls } = preview.map;
  const width = canvas.clientWidth;
  const [sx, sy] = gatherPreviewInside(preview.start, preview.map);
  //rocks can sit past the field edge, so their extent is part of the fit too
  const solids = preview.map.solids || [];
  const solidLeft = Math.min(0, ...solids.map(([west]) => west));
  const solidRight = Math.max(0, ...solids.map(([, , east]) => east));
  const solidBottom = Math.min(0, ...solids.map(([, south]) => south));
  const solidTop = Math.max(0, ...solids.map(([, , , north]) => north));
  const wall = (side) => (side in walls ? Math.max(0, walls[side]) + GATHER_PREVIEW_WALL : 0);
  const fitInto = (roomWidth, roomHeight) => {
    //the arrow ahead of the character needs room at every edge of the field, and an offset can put them outside it
    const arrow = GATHER_PREVIEW_KNOB + 12;
    const right = Math.max(fieldWidth / 2, sx, solidRight), left = Math.max(fieldWidth / 2, -sx, -solidLeft);
    const top = Math.max(fieldHeight / 2, sy, solidTop), bottom = Math.max(fieldHeight / 2, -sy, -solidBottom);
    const axis = (room, low, high, wallLow, wallHigh) => {
      //whichever of the wall and the arrow needs more room on each side sets the scale
      let scale = Infinity;
      for (const [a, pxA] of [[wallLow, 0], [low, arrow]]) for (const [b, pxB] of [[wallHigh, 0], [high, arrow]]) scale = Math.min(scale, (room - pxA - pxB) / (a + b));
      return scale;
    };
    const wallLeft = fieldWidth / 2 + wall("left"), wallRight = fieldWidth / 2 + wall("right");
    const wallTop = fieldHeight / 2 + wall("top"), wallBottom = fieldHeight / 2 + wall("bottom");
    const scale = Math.min(axis(roomWidth, left, right, wallLeft, wallRight), axis(roomHeight, bottom, top, wallBottom, wallTop));
    const need = (edge, wallEdge) => Math.max(edge * scale + arrow, wallEdge * scale);
    const [l, r, t, b] = [need(left, wallLeft), need(right, wallRight), need(top, wallTop), need(bottom, wallBottom)];
    return { scale, cx: (roomWidth + l - r) / 2, cy: (roomHeight + t - b) / 2, tall: t + b };
  };
  const mapHeight = (room, top) => Math.max(300, Math.min(500, fitInto(room, Infinity).tall + top));
  const place = (room, top) => {
    const height = mapHeight(room, top);
    const { scale, cx, cy } = fitInto(room, height - top);
    return { width, height, scale, cx, cy: cy + top };
  };
  //a field that would reach under the compass moves beside or below it, whichever leaves it larger
  const compass = GATHER_PREVIEW_COMPASS * 2 + 32, compassBottom = GATHER_PREVIEW_COMPASS * 2 + 45;
  let layout = place(width, 0);
  if (layout.cx + fieldWidth / 2 * layout.scale > width - compass && layout.cy - fieldHeight / 2 * layout.scale < compassBottom) {
    const beside = place(width - compass, 0), below = place(width, compassBottom);
    layout = beside.scale >= below.scale ? beside : below;
  }
  const { height, scale, cx, cy } = layout;
  return { width, height, scale, X: (x) => cx + x * scale, Y: (y) => cy - y * scale, toField: (px, py) => [(px - cx) / scale, (cy - py) / scale] };
}

//the same tile always gets the same number from 0 to 1, so the field doesn't change between draws
function gatherPreviewNoise(column, row, salt) {
  const v = Math.sin(column * 127.1 + row * 311.7 + salt * 74.7) * 43758.5453;
  return v - Math.floor(v);
}

function drawGatherPreviewFlower(g, x, y, size, color) {
  const petal = size * 0.3;
  g.fillStyle = GATHER_PREVIEW_COLORS[color];
  g.beginPath();
  for (const [dx, dy] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
    g.moveTo(x + dx * petal * 0.9 + petal * 0.72, y + dy * petal * 0.9);
    g.arc(x + dx * petal * 0.9, y + dy * petal * 0.9, petal * 0.72, 0, Math.PI * 2);
  }
  g.fill();
  g.fillStyle = color === "white" ? GATHER_PREVIEW_COLORS.pollen : GATHER_PREVIEW_COLORS.white;
  g.beginPath();
  g.arc(x, y, petal * 0.45, 0, Math.PI * 2);
  g.fill();
}

function drawGatherPreviewField(g, layout, map, loops) {
  const { X, Y, scale } = layout;
  const colors = GATHER_PREVIEW_COLORS;
  const left = -map.width / 2, top = map.height / 2;
  const columns = Math.round(map.width / GATHER_PREVIEW_TILE), rows = Math.round(map.height / GATHER_PREVIEW_TILE);

  //grass around the field
  g.fillStyle = colors.ground;
  g.fillRect(0, 0, layout.width, layout.height);
  g.strokeStyle = colors.groundDark;
  g.lineWidth = 2;
  g.beginPath();
  for (let i = 0; i * 22 < layout.width; i++) {
    for (let j = 0; j * 22 < layout.height; j++) {
      const x = i * 22 + gatherPreviewNoise(i, j, 1) * 18, y = j * 22 + gatherPreviewNoise(i, j, 2) * 18;
      g.moveTo(x - 3, y - 4); g.lineTo(x, y); g.lineTo(x + 3, y - 4);
    }
  }
  g.stroke();

  //tiles the player walks over: their feet cover about a tile
  const walked = new Set();
  const step = (x, y) => {
    for (const ox of [-1.5, 1.5]) for (const oy of [-1.5, 1.5]) {
      walked.add(Math.floor((x + ox - left) / GATHER_PREVIEW_TILE) + "," + Math.floor((top - y - oy) / GATHER_PREVIEW_TILE));
    }
  };
  for (const points of loops) {
    for (let i = 1; i < points.length; i++) {
      const [a, b] = [points[i - 1], points[i]];
      const steps = Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 2) || 1;
      for (let k = 0; k <= steps; k++) step(a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps);
    }
  }

  //the bed, then its tiles and flowers
  const tile = GATHER_PREVIEW_TILE * scale;
  g.fillStyle = colors.soil;
  g.fillRect(X(left) - 4, Y(top) - 4, map.width * scale + 8, map.height * scale + 10);
  const total = map.flowers.reduce((sum, share) => sum + share, 0);
  for (let row = 0; row < rows; row++) {
    for (let column = 0; column < columns; column++) {
      const x = X(left) + column * tile, y = Y(top) + row * tile;
      const isWalked = walked.has(column + "," + row);
      const alt = (row + column) % 2;
      g.fillStyle = isWalked ? (alt ? colors.walkedAlt : colors.walked) : (alt ? colors.tileAlt : colors.tile);
      g.fillRect(x, y, tile + 0.5, tile + 0.5);
      const pick = gatherPreviewNoise(column, row, 3) * total;
      const color = pick < map.flowers[0] ? "white" : pick < map.flowers[0] + map.flowers[1] ? "red" : "blue";
      const count = 1 + Math.floor(gatherPreviewNoise(column, row, 4) ** 3 * 3);
      const size = tile * (count === 1 ? 0.62 : 0.42) * (isWalked ? 0.6 : 1);
      const spots = { 1: [[0.5, 0.5]], 2: [[0.3, 0.32], [0.7, 0.68]], 3: [[0.5, 0.27], [0.27, 0.7], [0.73, 0.7]] }[count];
      g.globalAlpha = isWalked ? 0.45 : 1;
      for (const [fx, fy] of spots) drawGatherPreviewFlower(g, x + fx * tile, y + fy * tile, size, color);
      g.globalAlpha = 1;
    }
  }
}

//a blue bar along each wall and a block for anything else solid. The player stops at the edge
function drawGatherPreviewWalls(g, layout, map) {
  const { X, Y, scale } = layout;
  const { minX, maxX, minY, maxY } = gatherPreviewBounds(map);
  const thick = GATHER_PREVIEW_WALL * scale;
  //each bar runs to the outside of the walls it meets, or off the map
  const left = Number.isFinite(minX) ? X(minX) - thick : -thick, right = Number.isFinite(maxX) ? X(maxX) + thick : layout.width + thick;
  const top = Number.isFinite(maxY) ? Y(maxY) - thick : -thick, bottom = Number.isFinite(minY) ? Y(minY) + thick : layout.height + thick;
  g.fillStyle = GATHER_PREVIEW_COLORS.wall;
  if ("left" in map.walls) g.fillRect(left, top, thick, bottom - top);
  if ("right" in map.walls) g.fillRect(right - thick, top, thick, bottom - top);
  if ("top" in map.walls) g.fillRect(left, top, right - left, thick);
  if ("bottom" in map.walls) g.fillRect(left, bottom - thick, right - left, thick);
  for (const [west, south, east, north] of map.solids) g.fillRect(X(west), Y(north), (east - west) * scale, (north - south) * scale);
}

//the loops after the first, without arrows so the first one stands out
function drawGatherPreviewLater(g, { X, Y }, loops) {
  g.lineJoin = g.lineCap = "round";
  g.strokeStyle = GATHER_PREVIEW_COLORS.later;
  g.lineWidth = 2;
  for (const points of loops) {
    g.beginPath();
    points.forEach((p, i) => (i ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1]))));
    g.stroke();
  }
}

function drawGatherPreviewPath(g, { X, Y }, points) {
  if (points.length < 2) return;
  const colors = GATHER_PREVIEW_COLORS;
  g.lineJoin = g.lineCap = "round";
  for (const [color, width] of [[colors.casing, 6], [colors.path, 2.5]]) {
    g.strokeStyle = color;
    g.lineWidth = width;
    g.beginPath();
    points.forEach((p, i) => (i ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1]))));
    g.stroke();
  }
  const arrow = (x, y, angle, size) => {
    g.beginPath();
    g.moveTo(x + Math.cos(angle) * size, y + Math.sin(angle) * size);
    g.lineTo(x + Math.cos(angle + 2.4) * size, y + Math.sin(angle + 2.4) * size);
    g.lineTo(x + Math.cos(angle - 2.4) * size, y + Math.sin(angle - 2.4) * size);
    g.closePath();
    g.strokeStyle = colors.casing;
    g.lineWidth = 3;
    g.stroke();
    g.fillStyle = colors.path;
    g.fill();
  };
  //arrows along the way, far enough apart to follow
  let travelled = 0;
  for (let i = 1; i < points.length; i++) travelled += Math.hypot(X(points[i][0]) - X(points[i - 1][0]), Y(points[i][1]) - Y(points[i - 1][1]));
  const spacing = Math.max(80, travelled / 14);
  let since = 0, angle = 0;
  for (let i = 1; i < points.length; i++) {
    const ax = X(points[i - 1][0]), ay = Y(points[i - 1][1]), bx = X(points[i][0]), by = Y(points[i][1]);
    const length = Math.hypot(bx - ax, by - ay);
    if (length < 0.5) continue;
    angle = Math.atan2(by - ay, bx - ax);
    since += length;
    if (since > spacing && length > 22) {
      arrow((ax + bx) / 2, (ay + by) / 2, angle, 5.5);
      since = 0;
    }
  }
  const last = points[points.length - 1];
  arrow(X(last[0]), Y(last[1]), angle, 9);
}

//reach is how far out the spray starts, so it still shows around a character standing on it
function drawGatherPreviewSprinkler(g, x, y, reach) {
  const colors = GATHER_PREVIEW_COLORS;
  g.lineCap = "round";
  for (const [color, width] of [[colors.casing, 5], [colors.sprinkler, 2.5]]) {
    g.strokeStyle = color;
    g.lineWidth = width;
    g.beginPath();
    for (let i = 0; i < 8; i++) {
      const a = (i + 0.5) * Math.PI / 4;
      g.moveTo(x + Math.cos(a) * reach, y + Math.sin(a) * reach);
      g.lineTo(x + Math.cos(a) * (reach + reach / 3), y + Math.sin(a) * (reach + reach / 3));
    }
    g.stroke();
  }
  g.beginPath();
  g.arc(x, y, 6, 0, Math.PI * 2);
  g.fillStyle = colors.sprinkler;
  g.fill();
  g.strokeStyle = colors.outline;
  g.lineWidth = 2;
  g.stroke();
}

//where the facing knob sits, in pixels from the character
function gatherPreviewKnob() {
  const angle = -Math.PI / 2 - gatherPreviewTurns() * Math.PI / 4;
  return [Math.cos(angle) * GATHER_PREVIEW_KNOB, Math.sin(angle) * GATHER_PREVIEW_KNOB];
}

//the player from above, with the camera's view ahead of them
function drawGatherPreviewPlayer(g, x, y) {
  const colors = GATHER_PREVIEW_COLORS;
  g.save();
  g.translate(x, y);
  g.rotate(-gatherPreviewTurns() * Math.PI / 4);
  const view = g.createRadialGradient(0, 0, 10, 0, 0, 90);
  view.addColorStop(0, "rgba(255, 255, 255, 0.5)");
  view.addColorStop(1, "rgba(255, 255, 255, 0)");
  g.fillStyle = view;
  g.beginPath();
  g.moveTo(0, 0);
  g.arc(0, 0, 90, -Math.PI / 2 - 0.55, -Math.PI / 2 + 0.55);
  g.fill();
  //the knob that turns them
  g.strokeStyle = colors.outline;
  g.lineWidth = 5;
  g.beginPath(); g.moveTo(0, -12); g.lineTo(0, -GATHER_PREVIEW_KNOB + 8); g.stroke();
  g.strokeStyle = colors.shirt;
  g.lineWidth = 2;
  g.stroke();
  g.beginPath();
  g.moveTo(0, -GATHER_PREVIEW_KNOB - 9); g.lineTo(9, -GATHER_PREVIEW_KNOB + 6); g.lineTo(-9, -GATHER_PREVIEW_KNOB + 6);
  g.closePath();
  g.fillStyle = colors.shirt;
  g.strokeStyle = colors.outline;
  g.lineWidth = 2;
  g.lineJoin = "round";
  g.fill();
  g.stroke();
  //backpack behind, shoulders, then head
  const block = (color, bx, by, width, height) => {
    g.fillStyle = color;
    g.beginPath();
    g.rect(bx, by, width, height);
    g.fill();
    g.stroke();
  };
  block(colors.pack, -8, 4, 16, 9);
  block(colors.shirt, -14, -5, 28, 10);
  g.beginPath();
  g.arc(0, 0, 7.5, 0, Math.PI * 2);
  g.fillStyle = colors.hair;
  g.fill();
  g.stroke();
  g.restore();
}

//the needle and comb point at the hives, which are always on the same side of the map as in the game
function drawGatherPreviewCompass(g, { width }, hives) {
  const colors = GATHER_PREVIEW_COLORS;
  const radius = GATHER_PREVIEW_COMPASS, x = width - radius - 16, y = radius + 16;
  g.fillStyle = "rgba(14, 22, 13, 0.86)";
  g.beginPath();
  g.arc(x, y, radius + 6, 0, Math.PI * 2);
  g.fill();
  g.strokeStyle = "rgba(255, 255, 255, 0.45)";
  g.lineWidth = 1.5;
  g.beginPath();
  for (let i = 0; i < 8; i++) {
    const a = i * Math.PI / 4, inner = radius - (i % 2 ? 0 : 3);
    g.moveTo(x + Math.cos(a) * inner, y + Math.sin(a) * inner);
    g.lineTo(x + Math.cos(a) * (radius + 3), y + Math.sin(a) * (radius + 3));
  }
  g.stroke();
  g.save();
  g.translate(x, y);
  g.rotate({ top: 0, right: Math.PI / 2, bottom: Math.PI, left: -Math.PI / 2 }[hives]);
  g.fillStyle = colors.path;
  g.beginPath(); g.moveTo(0, -12); g.lineTo(5, 0); g.lineTo(-5, 0); g.fill();
  g.fillStyle = "rgba(255, 255, 255, 0.4)";
  g.beginPath(); g.moveTo(0, 16); g.lineTo(5, 0); g.lineTo(-5, 0); g.fill();
  //a cell of honeycomb
  g.translate(0, -radius + 5);
  g.beginPath();
  for (let i = 0; i < 6; i++) g.lineTo(Math.cos(i * Math.PI / 3) * 10, Math.sin(i * Math.PI / 3) * 10);
  g.closePath();
  g.fillStyle = colors.path;
  g.strokeStyle = colors.outline;
  g.lineWidth = 2.5;
  g.fill();
  g.stroke();
  g.beginPath();
  g.arc(0, 0, 3.2, 0, Math.PI * 2);
  g.fillStyle = "#a8690f";
  g.fill();
  g.restore();
  g.font = `600 12px ${getComputedStyle(document.documentElement).getPropertyValue("--font-ui").trim() || "sans-serif"}`;
  g.textAlign = "center";
  g.lineJoin = "round";
  g.strokeStyle = "rgba(14, 22, 13, 0.86)";
  g.lineWidth = 4;
  g.strokeText("Hives", x, y + radius + 22);
  g.fillStyle = "#ffffff";
  g.fillText("Hives", x, y + radius + 22);
}

function gatherPreviewFacingText(turns) {
  if (!turns) return "As you land";
  if (Math.abs(turns) === 4) return "Turned around";
  return `${Math.abs(turns) * 45}° ${turns > 0 ? "left" : "right"}`;
}

function drawGatherPreview() {
  const canvas = document.getElementById("gather-preview-canvas");
  const note = document.getElementById("gather-preview-note");
  const preview = gatherPreview;
  if (!canvas || !preview || !gatherPreviewOpen()) return;
  const { map } = preview;
  document.getElementById("gather-preview-map").hidden = !map;
  if (!map) {
    note.textContent = preview.note || "";
    note.hidden = !preview.note;
    return;
  }
  //a tall field has room for its details at the side
  document.getElementById("gather-preview-map").classList.toggle("tall", map.height > map.width);
  if (!canvas.clientWidth) return;

  //the map holds still while something is dragged, so it doesn't slide under the pointer
  const layout = gatherPreviewDrag?.layout || gatherPreviewLayout(canvas, preview);
  const { X, Y } = layout;
  const dpr = window.devicePixelRatio || 1;
  canvas.style.height = `${layout.height}px`;
  canvas.width = Math.round(layout.width * dpr);
  canvas.height = Math.round(layout.height * dpr);
  const g = canvas.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);

  const { points, later, blocked, drift } = gatherPreviewWalk(preview);
  drawGatherPreviewField(g, layout, map, [points, ...later]);
  drawGatherPreviewLater(g, layout, later);
  drawGatherPreviewWalls(g, layout, map);
  drawGatherPreviewPath(g, layout, points);

  //the start location, joined to where the offset moves the gather
  const [ox, oy] = gatherPreviewOffset();
  const [sx, sy] = gatherPreviewStartLocation(preview);
  const [px, py] = points[0];
  if (ox || oy) {
    g.strokeStyle = GATHER_PREVIEW_COLORS.white;
    g.lineWidth = 2;
    g.setLineDash([4, 5]);
    g.beginPath(); g.moveTo(X(sx), Y(sy)); g.lineTo(X(px), Y(py)); g.stroke();
    g.setLineDash([]);
    g.fillStyle = GATHER_PREVIEW_COLORS.outline;
    g.beginPath(); g.arc(X(sx), Y(sy), 6, 0, Math.PI * 2); g.fill();
    g.stroke();
  }
  for (const spot of preview.sprinklers) {
    const [x, y] = gatherPreviewInside(spot, map);
    drawGatherPreviewSprinkler(g, X(x), Y(y), Math.hypot(X(x) - X(px), Y(y) - Y(py)) < 8 ? 18 : 9);
  }
  drawGatherPreviewPlayer(g, X(px), Y(py));
  drawGatherPreviewCompass(g, layout, map.hives);

  //details
  const show = (id, text) => {
    const value = document.getElementById(id);
    value.textContent = text;
    value.parentElement.hidden = !text;
  };
  const flowers = (studs) => Math.round(studs / preview.studsPerFlower);
  const turns = gatherPreviewTurns();
  const facing = gatherPreviewFacingText(turns);
  const offset = [ox && `${Math.abs(ox)} ${ox < 0 ? "left" : "right"}`, oy && `${Math.abs(oy)} ${oy < 0 ? "down" : "up"}`].filter(Boolean).join(", ") || "None";
  const hasPath = points.length > 1;
  let covers = "", onField = "";
  if (hasPath) {
    //the loop the gather keeps repeating, which is the first one unless a wall lines it up somewhere else
    const repeated = drift || !later.length ? points : later[0];
    const [minX, maxX] = gatherPreviewRange(repeated.map((p) => p[0]));
    const [minY, maxY] = gatherPreviewRange(repeated.map((p) => p[1]));
    covers = `${flowers(maxX - minX)} × ${flowers(maxY - minY)} flowers`;
    let inside = 0, total = 0;
    for (let i = 1; i < repeated.length; i++) {
      const [a, b] = [repeated[i - 1], repeated[i]];
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]), steps = Math.ceil(length) || 1;
      for (let k = 0; k < steps; k++) {
        const t = (k + 0.5) / steps;
        if (Math.abs(a[0] + (b[0] - a[0]) * t) <= map.width / 2 && Math.abs(a[1] + (b[1] - a[1]) * t) <= map.height / 2) inside += length / steps;
      }
      total += length;
    }
    onField = total ? `${Math.round(inside / total * 100)}% of the path` : "";
  }
  document.getElementById("gather-preview-facing").textContent = facing;
  document.getElementById("gather-preview-offset").textContent = offset;
  document.getElementById("gather-preview-reset").disabled = !ox && !oy;
  show("gather-preview-loop", hasPath ? `${preview.seconds} s at ${preview.movespeed} move speed` : "");
  show("gather-preview-covers", covers);
  show("gather-preview-on-field", onField);
  let driftNote = "";
  if (drift) {
    const ways = [[drift[0], "left", "right"], [drift[1], "down", "up"]].filter(([studs]) => flowers(Math.abs(studs)));
    const by = ways.map(([studs, back, forward], i) => `${flowers(Math.abs(studs))}${i ? "" : " flowers"} ${studs < 0 ? back : forward}`).join(" and ");
    if (by) driftNote = `Each loop shifts ${by}, so the path drifts away unless something this map doesn't show stops it.`;
  }
  note.textContent = [preview.note, blocked && "A wall stops part of this path.", driftNote].filter(Boolean).join(" ");
  note.hidden = !note.textContent;
  const hivesText = { top: "ahead of", bottom: "behind", left: "to the left of", right: "to the right of" }[map.hives];
  canvas.setAttribute("aria-label", `Map of the ${preview.field} field as you land, with the hives ${hivesText} you. Facing: ${facing}. Sprinkler offset: ${offset}.${hasPath ? ` The path covers ${covers}, with ${onField} on the field.` : ""}`);
}

//move the sprinkler offset to the given flowers and save; the drawing follows right away and the macro's version replaces it
function setGatherPreviewOffset(x, y, save) {
  const round = (v) => Math.round(v / GATHER_PREVIEW_STEP) * GATHER_PREVIEW_STEP;
  const [ox, oy] = gatherPreviewOffset();
  const [nx, ny] = [round(x), round(y)];
  if (nx === ox && ny === oy) {
    if (save) saveField();
    return;
  }
  document.getElementById("sprinkler_offset_x").value = nx;
  document.getElementById("sprinkler_offset_y").value = ny;
  if (gatherPreview?.map) {
    const dx = (nx - ox) * gatherPreview.studsPerFlower, dy = (ny - oy) * gatherPreview.studsPerFlower;
    const shift = (p) => [p[0] + dx, p[1] + dy];
    const nextStart = shift(gatherPreview.start);
    const mode = gatherPreview.sprinklerMode;
    const nextSprinklers = mode?.count > 1 && mode?.spacing > 0
      ? gatherPreviewClampedSprinklers(mode.count, mode.spacing, gatherPreview.half, nextStart)
      : gatherPreview.sprinklers.map(shift);
    gatherPreview = { ...gatherPreview, start: nextStart, sprinklers: nextSprinklers };
    drawGatherPreview();
  }
  if (save) saveField();
}

//turn the camera setting to this many eighths left (right is negative), going around past a half turn
function setGatherPreviewTurns(turns, save) {
  const wrapped = turns > 4 ? turns - 8 : turns < -4 ? turns + 8 : turns;
  if (wrapped !== gatherPreviewTurns()) {
    setDropdownValue(document.getElementById("turn"), wrapped > 0 ? "left" : wrapped < 0 ? "right" : "none");
    if (wrapped) setDropdownValue(document.getElementById("turn_times"), Math.abs(wrapped));
    drawGatherPreview();
  }
  if (save) saveField();
}

function setupGatherPreview() {
  const canvas = document.getElementById("gather-preview-canvas");
  if (!canvas) return;
  const pointerAt = (event) => {
    const box = canvas.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  };
  //what the pointer would drag: the character ("move") or the arrow ahead of them ("turn")
  const handleAt = (event) => {
    if (!gatherPreview?.map) return null;
    const [x, y] = pointerAt(event);
    const { X, Y } = gatherPreviewLayout(canvas, gatherPreview);
    const start = gatherPreviewInside(gatherPreview.start, gatherPreview.map);
    const dx = x - X(start[0]), dy = y - Y(start[1]);
    const [kx, ky] = gatherPreviewKnob();
    if (Math.hypot(dx - kx, dy - ky) <= 15) return "turn";
    return Math.hypot(dx, dy) <= 19 ? "move" : null;
  };
  canvas.addEventListener("pointerdown", (event) => {
    const handle = handleAt(event);
    if (!handle) return;
    event.preventDefault();
    canvas.focus();
    canvas.setPointerCapture(event.pointerId);
    const layout = gatherPreviewLayout(canvas, gatherPreview);
    const start = gatherPreviewInside(gatherPreview.start, gatherPreview.map);
    const [x, y] = layout.toField(...pointerAt(event));
    gatherPreviewDrag = {
      handle,
      layout,
      start,
      grab: [x - start[0], y - start[1]],
      origin: gatherPreviewStartLocation(gatherPreview),
    };
    canvas.classList.add("dragging");
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!gatherPreviewDrag) {
      canvas.classList.toggle("grabbable", Boolean(handleAt(event)));
      return;
    }
    const { handle, layout, start, grab, origin } = gatherPreviewDrag;
    const [x, y] = layout.toField(...pointerAt(event));
    if (handle === "turn") {
      if (Math.hypot(x - start[0], y - start[1]) * layout.scale < 8) return;
      setGatherPreviewTurns(Math.round(Math.atan2(start[0] - x, y - start[1]) / (Math.PI / 4)), false);
      return;
    }
    const per = gatherPreview.studsPerFlower;
    setGatherPreviewOffset((x - grab[0] - origin[0]) / per, (y - grab[1] - origin[1]) / per, false);
  });
  const endDrag = () => {
    if (!gatherPreviewDrag) return;
    // Redraw with the drag's own layout so the map does not rescale the moment the pointer lifts.
    drawGatherPreview();
    gatherPreviewDrag = null;
    canvas.classList.remove("dragging");
    saveField();
  };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("keydown", (event) => {
    if (!gatherPreview?.map || event.ctrlKey || event.metaKey || event.altKey) return;
    const move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[event.key];
    //the same keys that turn the camera in the game
    const turn = { ",": 1, ".": -1 }[event.key];
    if (!move && !turn) return;
    event.preventDefault();
    if (turn) return setGatherPreviewTurns(gatherPreviewTurns() + turn, true);
    const [ox, oy] = gatherPreviewOffset();
    setGatherPreviewOffset(ox + move[0] * GATHER_PREVIEW_STEP, oy + move[1] * GATHER_PREVIEW_STEP, true);
  });
  document.getElementById("gather-preview-reset").addEventListener("click", () => setGatherPreviewOffset(0, 0, true));
  document.getElementById("gather-preview-turn-left").addEventListener("click", () => setGatherPreviewTurns(gatherPreviewTurns() + 1, true));
  document.getElementById("gather-preview-turn-right").addEventListener("click", () => setGatherPreviewTurns(gatherPreviewTurns() - 1, true));
  document.getElementById("gather-preview").addEventListener("toggle", refreshGatherPreview);
  //observe the content rather than the canvas so an unmapped/error hidden canvas still refreshes on tab return
  const container = document.getElementById("gather-preview-content");
  let wasHidden = container.clientWidth === 0;
  new ResizeObserver(() => {
    const hidden = container.clientWidth === 0;
    if (wasHidden && !hidden) {
      refreshGatherPreview();
    } else if (!hidden) {
      drawGatherPreview();
    }
    wasHidden = hidden;
  }).observe(container);
}

//show this gather-list entry's saved settings
async function loadGatherEntryInputs() {
  const entry = fieldNo;
  const data = normalizeGatherFieldData(await eel.loadGatherEntry(entry - 1)());
  //another entry was selected while this one loaded; its own load will fill the page
  if (entry !== fieldNo) return;
  setActiveGatherFieldData(data);
  showGatherPatternOptions(data.shape);
  loadInputs(data);
  updateGatherPatternUI();
}

//save this gather-list entry's settings; if that fails, tell the user and show the saved ones again
//the form still shows the previous entry while a newly selected one loads, so edits in that gap are not saved
let gatherEntryLoading = false;
async function persistGatherField(fieldData) {
  if (gatherEntryLoading) return;
  const field = getInputValue("field");
  try {
    await eel.saveGatherEntry(fieldNo - 1, field, fieldData)();
  } catch (error) {
    alert(`Field ${fieldNo} settings were not saved: ${error?.errorText || error}`);
    await loadGatherEntryInputs();
  }
}

function saveField() {
  // Validate goo_interval minimum value
  const gooIntervalElement = document.getElementById("goo_interval");
  if (gooIntervalElement && gooIntervalElement.value) {
    const value = parseInt(gooIntervalElement.value);
    if (value < 3) {
      gooIntervalElement.value = 3;
    }
  }

  let fieldData = getGatherFieldDataFromInputs();
  fieldData = rememberGatherPatternPreset(fieldData, fieldData.shape);
  setActiveGatherFieldData(fieldData);
  updateGatherPatternUI();
  persistGatherField(fieldData);
}

function saveFieldPatternChange() {
  let fieldData = getGatherFieldDataFromInputs();
  const previousPattern =
    activeGatherPattern || activeGatherFieldData.shape || fieldData.shape;
  const selectedPattern = fieldData.shape;

  fieldData = rememberGatherPatternPreset(fieldData, previousPattern);

  const presets = getGatherPatternPresets(fieldData);
  const selectedPreset = presets[selectedPattern];
  if (selectedPreset && typeof selectedPreset === "object") {
    fieldData = {
      ...fieldData,
      ...selectedPreset,
      shape: selectedPattern,
      pattern_presets: presets,
    };
  } else if (DEFAULT_AI_PATTERN_PRESETS[selectedPattern]) {
    fieldData = applyDefaultAIPatternPreset(fieldData, selectedPattern);
    fieldData.pattern_presets = presets;
  } else {
    fieldData.shape = selectedPattern;
  }

  fieldData = rememberGatherPatternPreset(fieldData, selectedPattern);
  setActiveGatherFieldData(fieldData);
  showGatherPatternOptions(selectedPattern);
  loadInputs(fieldData);
  updateGatherPatternUI();
  persistGatherField(fieldData);
}
//save the fields_enabled
async function updateFieldEnable(ele) {
  const fields_enabled = (await loadSettings()).fields_enabled;
  fields_enabled[fieldNo - 1] = ele.checked;
  await saveSettingValue("profile", "fields_enabled", fields_enabled);
}

//point this entry at the field selected in the dropdown; it starts from that field's default settings
async function loadAndSaveField(ele) {
  try {
    await eel.setGatherEntryField(fieldNo - 1, getDropdownValue(ele))();
  } catch (error) {
    await rejectSettingChange("field", String(error?.errorText || error));
    setDropdownValue(ele, (await loadSettings()).fields[fieldNo - 1]);
  }
  await loadGatherEntryInputs();
}

const MIN_GATHER_FIELD_COUNT = 3;

//one tab per configured field, kept in front of the + button; the x shows once there are more than the minimum
function renderGatherTabs(count) {
  const tabs = document.getElementsByClassName("gather-tab-item");
  while (tabs.length > count) tabs[tabs.length - 1].remove();
  const addButton = document.getElementById("add-field-button");
  for (let i = tabs.length + 1; i <= count; i++) {
    const tab = document.createElement("div");
    tab.id = `field-${i}`;
    tab.className = "gather-tab-item";
    tab.innerHTML = `Field ${i}<span class="gather-remove-field" title="Remove this field" aria-label="Remove field ${i}">&times;</span>`;
    addButton.before(tab);
  }
  addButton.parentElement.classList.toggle("can-remove-field", count > MIN_GATHER_FIELD_COUNT);
}

//the lists are saved in one write so a running macro never reads them with different lengths
async function saveGatherFields(fields, fields_enabled, fields_settings) {
  try {
    await eel.saveDictProfileSettings({ fields, fields_enabled, fields_settings })();
    return true;
  } catch (error) {
    await rejectSettingChange("fields", String(error?.errorText || error));
    return false;
  }
}

async function removeGatherField(number) {
  const settings = await loadSettings();
  const fields = settings.fields.filter((_, i) => i !== number - 1);
  const fields_enabled = settings.fields_enabled.filter((_, i) => i !== number - 1);
  const fields_settings = (settings.fields_settings || []).filter((_, i) => i !== number - 1);
  if (fields.length < MIN_GATHER_FIELD_COUNT) return;
  if (!(await saveGatherFields(fields, fields_enabled, fields_settings))) return;
  const current = Number(fieldNo);
  const next = number < current ? current - 1 : Math.min(current, fields.length);
  await switchGatherTab(document.getElementById(`field-${next}`));
}

async function addGatherField() {
  const settings = await loadSettings();
  const fields = [...settings.fields, "pine tree"];
  const fields_enabled = [...settings.fields_enabled, false];
  //the new entry starts from its field's default settings
  const fields_settings = [...(settings.fields_settings || []), ...Array(fields.length - (settings.fields_settings || []).length).fill({})].slice(0, fields.length);
  fields_settings[fields.length - 1] = (await eel.loadFields()())["pine tree"];
  if (!(await saveGatherFields(fields, fields_enabled, fields_settings))) return;
  renderGatherTabs(fields.length);
  await switchGatherTab(document.getElementById(`field-${fields.length}`));
}

async function switchGatherTab(target) {
  const settings = await loadSettings();
  renderGatherTabs(Math.max(settings.fields.length, MIN_GATHER_FIELD_COUNT));
  if (!target.isConnected) target = document.getElementById("field-1");
  setActiveSubtab("activeGatherSubtab", target.id);
  fieldNo = target.id.split("-")[1];
  gatherEntryLoading = true;
  try {
    Array.from(document.getElementsByClassName("gather-tab-item")).forEach((x) =>
      x.classList.remove("active")
    );
    target.classList.add("active");
    document.getElementById("gather-field").innerText = `Gather Field ${fieldNo}`;
    document.getElementById("gather").scrollTo(0, 0);
    //load the fields
    const fieldDropdown = document.getElementById("field");
    setDropdownValue(fieldDropdown, settings.fields[fieldNo - 1]);
    document.getElementById("field_enable").checked =
      settings.fields_enabled[fieldNo - 1];
    await loadGatherPatterns();
    await loadGatherEntryInputs();
  } finally {
    //a newer switch keeps its own load going; only the latest one reopens saving
    if (target.id.split("-")[1] === fieldNo) gatherEntryLoading = false;
  }
}

//a click on add or remove while the previous one is still saving is ignored, because the tabs on screen are out of date until it finishes
let fieldOperationRunning = false;
async function runFieldOperation(operation) {
  if (fieldOperationRunning) return;
  fieldOperationRunning = true;
  try {
    await operation();
  } finally {
    fieldOperationRunning = false;
  }
}

$("#gather-placeholder")
  .load("../htmlImports/tabs/gather.html", async () => {
    setupGatherPreview();
    renderGatherTabs(Math.max((await loadSettings()).fields.length, MIN_GATHER_FIELD_COUNT));
    await switchGatherTab(
      document.getElementById(getActiveSubtab("activeGatherSubtab", "field-1"))
    );
  }) //load gather tab, restore active field once its done loading
  .on("click", "#add-field-button", () => runFieldOperation(addGatherField))
  .on("click", ".gather-remove-field", (event) => {
    event.stopPropagation();
    const number = Number(event.currentTarget.parentElement.id.split("-")[1]);
    runFieldOperation(() => removeGatherField(number));
  })
  .on("click", ".gather-tab-item", (event) =>
    switchGatherTab(event.currentTarget)
  ) //navigate between fields
  .on("click", "#import-patterns-button", async (event) => {
    event.preventDefault();

    // Create a file input to select .py or .ahk pattern files
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.py,.ahk';
    input.multiple = true;
    input.onchange = async (e) => {
      const files = Array.from(e.target.files || []);
      if (files.length === 0) return;
      const patterns = [];
      for (const file of files) {
        try {
          const text = await file.text();
          patterns.push({ name: file.name, content: text });
        } catch (err) {
          console.error('Failed to read file', file.name, err);
        }
      }

      try {
        const result = await eel.importPatterns(patterns)();
        let msg = '';
        if (result.saved && result.saved.length) msg += `Saved: ${result.saved.join(', ')}\n`;
        if (result.errors && result.errors.length) msg += `Errors: ${result.errors.join(', ')}`;
        if (!msg) msg = 'No files were processed.';
        alert(msg);
        // refresh pattern dropdown
        await loadGatherPatterns();
        showGatherPatternOptions(getSelectedGatherPattern());
        const hiddenDropdown = document.getElementById("hidden_patterns");
        if (hiddenDropdown) {
          const hidden = getDropdownValue(hiddenDropdown);
          setDropdownData("hidden_patterns", gatherPatterns);
          setDropdownValue(hiddenDropdown, hidden);
        }
        updateGatherPatternUI();
      } catch (err) {
        console.error(err);
        alert('Failed to import patterns.');
      }
    };
    input.click();
  })
  .on("click", "#reset-field-button", async (event) => {
    event.preventDefault();

    const fieldDropdown = document.getElementById("field");
    const currentFieldName = getDropdownValue(fieldDropdown);

    if (!currentFieldName) {
      alert("Please select a field first.");
      return;
    }

    const confirmReset = confirm(
      `Reset Field ${fieldNo} (${currentFieldName}) to the macro's default settings? This can't be undone.`
    );

    if (!confirmReset) {
      return;
    }

    try {
      const success = await eel.resetFieldToDefault(currentFieldName, fieldNo - 1)();

      if (success) {
        await loadGatherEntryInputs();
        alert(
          `Reset Field ${fieldNo} (${currentFieldName}) to the default settings.`
        );
      } else {
        alert(
          `Failed to reset "${currentFieldName}" field settings. Field may not exist in default settings.`
        );
      }
    } catch (error) {
      console.error("Error resetting field:", error);
      alert("An error occurred while resetting field settings.");
    }
  })
  .on("click", "#save-field-defaults-button", async (event) => {
    event.preventDefault();
    const currentFieldName = getSelectedGatherField();
    if (!currentFieldName) return;
    if (!confirm(`Use Field ${fieldNo}'s settings as the defaults for ${currentFieldName}? Quests, planters, boosted fields and new entries in ${currentFieldName} gather with the defaults.`)) return;
    try {
      await eel.saveField(currentFieldName, getGatherFieldDataFromInputs())();
      alert(`Saved as the defaults for ${currentFieldName}.`);
    } catch (error) {
      alert(`The defaults for ${currentFieldName} were not saved: ${error?.errorText || error}`);
    }
  })
  .on("click", "#export-field-button", async (event) => {
    event.preventDefault();

    const fieldDropdown = document.getElementById("field");
    const currentFieldName = getDropdownValue(fieldDropdown);

    if (!currentFieldName) {
      alert("Please select a field first.");
      return;
    }

    try {
      const jsonSettings = await eel.exportFieldSettings(currentFieldName, fieldNo - 1)();

      if (jsonSettings) {
        // Parse JSON to extract metadata
        let metadata = {};
        try {
          const parsedData = JSON.parse(jsonSettings);
          metadata = parsedData.metadata || {};
        } catch (e) {
          // If parsing fails, that's okay - just use empty metadata
        }

        await navigator.clipboard.writeText(jsonSettings);
        
        // Build success message with metadata
        let successMsg = `Settings for "${currentFieldName}" exported and copied to clipboard!`;
        if (metadata.macro_version) {
          successMsg += `\n\nExport details:\nMacro version: ${metadata.macro_version}`;
        }
        if (metadata.export_date) {
          successMsg += `\nExported: ${new Date(metadata.export_date).toLocaleString()}`;
        }
        
        alert(successMsg);
      } else {
        alert("Failed to export field settings. Field may not exist.");
      }
    } catch (error) {
      console.error("Error exporting field settings:", error);
      alert("An error occurred while exporting field settings.");
    }
  })
  .on("click", "#import-field-button", async (event) => {
    event.preventDefault();

    const fieldDropdown = document.getElementById("field");
    const currentFieldName = getDropdownValue(fieldDropdown);

    if (!currentFieldName) {
      alert("Please select a field first.");
      return;
    }

    // Show the import modal
    const modal = document.getElementById("import-modal");
    const textarea = document.getElementById("import-json-textarea");
    textarea.value = "";
    modal.style.display = "flex";
  })
  .on("click", "#cancel-import-button", (event) => {
    event.preventDefault();
    document.getElementById("import-modal").style.display = "none";
  })
  .on("click", "#confirm-import-button", async (event) => {
    event.preventDefault();

    const fieldDropdown = document.getElementById("field");
    const currentFieldName = getDropdownValue(fieldDropdown);
    const textarea = document.getElementById("import-json-textarea");
    const jsonSettings = textarea.value.trim();

    if (!jsonSettings) {
      alert("Please paste JSON settings to import.");
      return;
    }

    try {
      const result = await eel.importFieldSettings(currentFieldName, jsonSettings, fieldNo - 1)();

      if (result && result.success) {
        await loadGatherEntryInputs();
        document.getElementById("import-modal").style.display = "none";

        // Build success message with metadata
        let successMsg = `Successfully imported settings for "${currentFieldName}"!`;
        
        // Add metadata information if available
        if (result.imported_from_field && result.imported_from_field !== "unknown") {
          successMsg += `\n\nImported from field: ${result.imported_from_field}`;
        }
        if (result.macro_version && result.macro_version !== "unknown") {
          successMsg += `\nMacro version: ${result.macro_version}`;
        }
        
        // Add pattern replacement information
        if (result.missing_patterns && result.missing_patterns.length > 0) {
          const patternMsg = result.missing_patterns.join(", ");
          successMsg += `\n\nNote: Some patterns were not found and were replaced:\n${patternMsg}`;
        }
        if (result.warnings && result.warnings.length > 0) {
          successMsg += `\n\nWarnings:\n${result.warnings.join("\n")}`;
        }
        
        alert(successMsg);
      } else {
        alert("Failed to import field settings. Please check your JSON format.");
      }
    } catch (error) {
      console.error("Error importing field settings:", error);
      alert("An error occurred while importing field settings. Please check your JSON format.");
    }
  })
  .on("click", "#configure-fuzzy-ai-tokens-button", (event) => {
    event.preventDefault();
    openFuzzyAITokenPopup();
  })
  .on("click", "#cancel-fuzzy-ai-tokens-button", (event) => {
    event.preventDefault();
    closeFuzzyAITokenPopup();
  })
  .on("click", "#save-fuzzy-ai-tokens-button", async (event) => {
    event.preventDefault();
    await saveFuzzyAITokenPopup();
  })
  .on("click", "#select-all-fuzzy-ai-tokens-button, #select-none-fuzzy-ai-tokens-button", function(event) {
    event.preventDefault();
    const checked = event.currentTarget.id === "select-all-fuzzy-ai-tokens-button";
    document.querySelectorAll(".fuzzy-ai-token-row:not([hidden])").forEach((row) => {
      // Select all leaves duped tokens as they are, so they only turn on by hand
      if (checked && row.tokenMembers[0].name.startsWith("Duped ")) return;
      setTokenRow(row, checked);
    });
    renderFuzzyAITokenListFromRows();
  })
  .on("click", "#fuzzy-ai-token-modal", function(event) {
    if (event.target === this) {
      closeFuzzyAITokenPopup();
    }
  })
  .on("dragstart", ".fuzzy-ai-token-row", function(event) {
    event.currentTarget.classList.add("dragging");
    if (event.originalEvent?.dataTransfer) {
      event.originalEvent.dataTransfer.effectAllowed = "move";
      event.originalEvent.dataTransfer.setData("text/plain", "");
    }
  })
  .on("dragend", ".fuzzy-ai-token-row", function(event) {
    event.currentTarget.classList.remove("dragging");
    renderFuzzyAITokenListFromRows();
  })
  .on("dragover", "#fuzzy-ai-token-list", function(event) {
    event.preventDefault();
    const draggingRow = document.querySelector(".fuzzy-ai-token-row.dragging");
    if (!draggingRow) return;

    const afterElement = getFuzzyAITokenDragAfterElement(
      event.currentTarget,
      event.originalEvent.clientY
    );
    if (afterElement == null) {
      event.currentTarget.appendChild(draggingRow);
    } else {
      event.currentTarget.insertBefore(draggingRow, afterElement);
    }
  })
  .on("drop", "#fuzzy-ai-token-list", function(event) {
    event.preventDefault();
    renderFuzzyAITokenListFromRows();
  })
  .on("click", ".fuzzy-ai-token-up", (event) => moveTokenRow(event.currentTarget.closest(".fuzzy-ai-token-row"), -1))
  .on("click", ".fuzzy-ai-token-down", (event) => moveTokenRow(event.currentTarget.closest(".fuzzy-ai-token-row"), 1))
  .on("click", "#import-modal", function(event) {
    // Close modal when clicking outside the modal content
    if (event.target === this) {
      $(this).hide();
    }
  });
