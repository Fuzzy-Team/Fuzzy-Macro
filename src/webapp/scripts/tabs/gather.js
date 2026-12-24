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
let gatherPreviewDrag = null;
const GATHER_PREVIEW_STEP = 0.5; //flowers per arrow key press and drag snap
const GATHER_PREVIEW_TILE = 4; //studs per flower tile on the map
const GATHER_PREVIEW_KNOB = 40; //pixels from the character to the facing arrow
const GATHER_PREVIEW_WALL = 5; //studs thick the walls are drawn
const GATHER_PREVIEW_LOOPS = 30; //loops to try before calling a path one that never settles
const GATHER_PREVIEW_DRIFT_LOOPS = 5; //loops drawn of a path that never settles
const GATHER_PREVIEW_COMPASS = [92, 105]; //pixels the compass takes from the top right corner
const GATHER_PREVIEW_COLORS = {
  ground: "#2c4a2b", grass: "#264126", soil: "#1f3a20", tiles: ["#3d8a42", "#388140"], walked: ["#24542b", "#215028"],
  flowers: ["#f3f5ec", "#ea4b35", "#4a6df0"], wall: "#2f6fe0", path: "#ffd24a", later: "rgba(255, 210, 74, 0.5)",
  casing: "rgba(12, 28, 14, 0.75)", sprinkler: "#62dcea", white: "#f3f5ec", hair: "#4a3527", pack: "#b9452f", outline: "#14240f",
};

function refreshGatherPreview() {
  clearTimeout(gatherPreviewTimer);
  //the pattern only runs while the map is showing
  if (!document.getElementById("gather-preview")?.open) return;
  const timer = setTimeout(async () => {
    let preview;
    try {
      preview = await eel.getGatherPreview(getSelectedGatherField(), getGatherFieldDataFromInputs())();
    } catch (error) {
      preview = { map: null, note: `The preview could not load: ${error?.errorText || error}` };
    }
    //skip it when a newer request is on its way
    if (timer !== gatherPreviewTimer || gatherPreviewDrag) return;
    gatherPreview = preview;
    drawGatherPreview();
  }, 150);
  gatherPreviewTimer = timer;
}

function gatherPreviewOffset() {
  return ["sprinkler_offset_x", "sprinkler_offset_y"].map((id) => Number(document.getElementById(id).value) || 0);
}

//eighth turns of the camera from how it faces on landing, left positive
function gatherPreviewTurns() {
  const [turn, times] = ["turn", "turn_times"].map((id) => getDropdownValue(document.getElementById(id)));
  return (Number(times) || 0) * ({ left: 1, right: -1 }[turn] || 0);
}

//how far the player can walk each way, in studs from the field center
function gatherPreviewBounds({ width, height, walls }) {
  const limit = (side, half) => (side in walls ? half + walls[side] : Infinity);
  return { minX: -limit("left", width / 2), maxX: limit("right", width / 2), minY: -limit("bottom", height / 2), maxY: limit("top", height / 2) };
}

const gatherPreviewClamp = (value, min, max) => Math.max(min, Math.min(max, value));

function gatherPreviewSolidAt(x, y, { solids }) {
  return solids.find(([west, south, east, north]) => x > west && x < east && y > south && y < north);
}

//the nearest place the player can stand
function gatherPreviewInside([x, y], map) {
  const { minX, maxX, minY, maxY } = gatherPreviewBounds(map);
  const cx = gatherPreviewClamp(x, minX, maxX), cy = gatherPreviewClamp(y, minY, maxY);
  const solid = gatherPreviewSolidAt(cx, cy, map);
  if (!solid) return [cx, cy];
  const [west, south, east, north] = solid;
  const distance = ([px, py]) => Math.hypot(px - cx, py - cy);
  return [[west, cy], [east, cy], [cx, south], [cx, north]]
    .filter(([px, py]) => px >= minX && px <= maxX && py >= minY && py <= maxY)
    .sort((a, b) => distance(a) - distance(b))[0];
}

//one loop of the pattern from here, turned with the camera. The player slides along a wall instead of passing it
function gatherPreviewLoop(path, [x, y], map) {
  const { minX, maxX, minY, maxY } = gatherPreviewBounds(map);
  const angle = gatherPreviewTurns() * Math.PI / 4, cos = Math.cos(angle), sin = Math.sin(angle);
  const points = [[x, y]];
  let blocked = false;
  for (let i = 1; i < path.length; i++) {
    const mx = path[i][0] - path[i - 1][0], my = path[i][1] - path[i - 1][1];
    //half a stud at a time, adding a point wherever a wall bends the move
    const steps = Math.ceil(Math.hypot(mx, my) * 2);
    const dx = (mx * cos - my * sin) / steps, dy = (mx * sin + my * cos) / steps;
    let before = null;
    for (let k = 0; k < steps; k++) {
      let nx = gatherPreviewClamp(x + dx, minX, maxX);
      if (gatherPreviewSolidAt(nx, y, map)) nx = x;
      let ny = gatherPreviewClamp(y + dy, minY, maxY);
      if (gatherPreviewSolidAt(nx, ny, map)) ny = y;
      const stopped = (Math.abs(nx - x - dx) > 1e-6 ? 1 : 0) + (Math.abs(ny - y - dy) > 1e-6 ? 2 : 0);
      if (before !== null && stopped !== before) points.push([x, y]);
      blocked = blocked || stopped > 0;
      before = stopped;
      [x, y] = [nx, ny];
    }
    points.push([x, y]);
  }
  return { points, blocked, moved: [x - points[0][0], y - points[0][1]] };
}

//the gather repeats the pattern from wherever the last loop ended, so a path that ends off its start moves over until a wall lines
//it up. Returns the first loop, the later loops worth drawing, and how far a path that never lines up moves each loop
function gatherPreviewWalk({ path, start, map, driftCompensation }) {
  const loops = [gatherPreviewLoop(path, gatherPreviewInside(start, map), map)];
  const last = () => loops[loops.length - 1];
  const drifting = () => !driftCompensation && Math.hypot(...last().moved) >= 0.5;
  while (drifting() && loops.length < GATHER_PREVIEW_LOOPS) loops.push(gatherPreviewLoop(path, last().points[last().points.length - 1], map));
  const later = drifting() ? loops.slice(1, GATHER_PREVIEW_DRIFT_LOOPS) : loops.slice(1).slice(-1);
  return {
    points: loops[0].points,
    later: later.map((loop) => loop.points),
    blocked: [loops[0], ...later].some((loop) => loop.blocked),
    drift: drifting() ? last().moved : null,
  };
}

//screen transform fitting the field and its walls. The path can run off the map, so the map keeps its size while settings change
function gatherPreviewLayout(canvas, { map, start }) {
  const width = canvas.clientWidth;
  const halfWidth = map.width / 2, halfHeight = map.height / 2;
  const [sx, sy] = gatherPreviewInside(start, map);
  //the arrow ahead of the character needs room at every edge of the field, and an offset can put them outside it
  const arrow = GATHER_PREVIEW_KNOB + 12;
  //studs from the center to whatever needs room for the arrow, then to the outside of the wall, which doesn't
  const reach = (side, half, offset, edge) => [
    Math.max(half, offset, ...map.solids.map((solid) => Math.abs(solid[edge]))),
    half + (side in map.walls ? Math.max(0, map.walls[side]) + GATHER_PREVIEW_WALL : 0),
  ];
  const left = reach("left", halfWidth, -sx, 0), right = reach("right", halfWidth, sx, 2);
  const bottom = reach("bottom", halfHeight, -sy, 1), top = reach("top", halfHeight, sy, 3);
  const fit = (room, low, high) => Math.min(...low.flatMap((a, i) => high.map((b, j) => (room - arrow * (2 - i - j)) / (a + b))));
  const place = (room, above) => {
    let scale = fit(room, left, right);
    const need = ([edge, wall]) => Math.max(edge * scale + arrow, wall * scale);
    const height = gatherPreviewClamp(need(top) + need(bottom) + above, 300, 500);
    scale = Math.min(scale, fit(height - above, bottom, top));
    return { height, scale, cx: (room + need(left) - need(right)) / 2, cy: (height + above + need(top) - need(bottom)) / 2 };
  };
  //a field that would reach under the compass moves beside or below it, whichever leaves it larger
  const [compassWidth, compassHeight] = GATHER_PREVIEW_COMPASS;
  let layout = place(width, 0);
  if (layout.cx + halfWidth * layout.scale > width - compassWidth && layout.cy - halfHeight * layout.scale < compassHeight) {
    const beside = place(width - compassWidth, 0), below = place(width, compassHeight);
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

function drawGatherPreviewDot(g, x, y, radius, color) {
  g.fillStyle = color;
  g.beginPath();
  g.arc(x, y, radius, 0, Math.PI * 2);
  g.fill();
}

function drawGatherPreviewLine(g, { X, Y }, points, color, width) {
  g.strokeStyle = color;
  g.lineWidth = width;
  g.lineJoin = g.lineCap = "round";
  g.beginPath();
  for (const [x, y] of points) g.lineTo(X(x), Y(y));
  g.stroke();
}

function drawGatherPreviewField(g, { X, Y, scale, width, height }, map, loops) {
  const colors = GATHER_PREVIEW_COLORS;
  const left = -map.width / 2, top = map.height / 2;

  //grass around the field
  g.fillStyle = colors.ground;
  g.fillRect(0, 0, width, height);
  g.strokeStyle = colors.grass;
  g.lineWidth = 2;
  g.beginPath();
  for (let i = 0; i * 22 < width; i++) {
    for (let j = 0; j * 22 < height; j++) {
      const x = i * 22 + gatherPreviewNoise(i, j, 1) * 18, y = j * 22 + gatherPreviewNoise(i, j, 2) * 18;
      g.moveTo(x - 3, y - 4); g.lineTo(x, y); g.lineTo(x + 3, y - 4);
    }
  }
  g.stroke();

  //tiles the player walks over: their feet cover about a tile
  const walked = new Set();
  for (const points of loops) {
    for (let i = 1; i < points.length; i++) {
      const [[ax, ay], [bx, by]] = [points[i - 1], points[i]];
      const steps = Math.ceil(Math.hypot(bx - ax, by - ay) / 2) || 1;
      for (let k = 0; k <= steps; k++) for (const ox of [-1.5, 1.5]) for (const oy of [-1.5, 1.5]) {
        const x = ax + (bx - ax) * k / steps + ox, y = ay + (by - ay) * k / steps + oy;
        walked.add(Math.floor((x - left) / GATHER_PREVIEW_TILE) + "," + Math.floor((top - y) / GATHER_PREVIEW_TILE));
      }
    }
  }

  //the bed, then its tiles and flowers
  const tile = GATHER_PREVIEW_TILE * scale;
  g.fillStyle = colors.soil;
  g.fillRect(X(left) - 4, Y(top) - 4, map.width * scale + 8, map.height * scale + 10);
  for (let row = 0; row * GATHER_PREVIEW_TILE < map.height; row++) {
    for (let column = 0; column * GATHER_PREVIEW_TILE < map.width; column++) {
      const x = X(left) + column * tile, y = Y(top) + row * tile;
      const isWalked = walked.has(column + "," + row);
      g.fillStyle = (isWalked ? colors.walked : colors.tiles)[(row + column) % 2];
      g.fillRect(x, y, tile + 0.5, tile + 0.5);
      const pick = gatherPreviewNoise(column, row, 3), [white, red] = map.flowers;
      const color = pick < white ? 0 : pick < white + red ? 1 : 2;
      const count = Math.floor(gatherPreviewNoise(column, row, 4) ** 3 * 3);
      const petal = tile * (count ? 0.126 : 0.186) * (isWalked ? 0.6 : 1);
      const spots = [[[0.5, 0.5]], [[0.3, 0.32], [0.7, 0.68]], [[0.5, 0.27], [0.27, 0.7], [0.73, 0.7]]][count];
      g.globalAlpha = isWalked ? 0.45 : 1;
      for (const [fx, fy] of spots) {
        const cx = x + fx * tile, cy = y + fy * tile;
        for (const [dx, dy] of [[-0.9, 0], [0.9, 0], [0, -0.9], [0, 0.9]]) drawGatherPreviewDot(g, cx + dx * petal, cy + dy * petal, petal * 0.72, colors.flowers[color]);
        drawGatherPreviewDot(g, cx, cy, petal * 0.45, color ? colors.white : colors.path);
      }
      g.globalAlpha = 1;
    }
  }
}

//a blue bar along each wall and a block for anything else solid. The player stops at the edge
function drawGatherPreviewWalls(g, { X, Y, scale, width, height }, map) {
  const { minX, maxX, minY, maxY } = gatherPreviewBounds(map);
  const thick = GATHER_PREVIEW_WALL * scale;
  //each bar runs to the outside of the walls it meets, or off the map
  const left = Math.max(X(minX), 0) - thick, right = Math.min(X(maxX), width) + thick;
  const top = Math.max(Y(maxY), 0) - thick, bottom = Math.min(Y(minY), height) + thick;
  g.fillStyle = GATHER_PREVIEW_COLORS.wall;
  if ("left" in map.walls) g.fillRect(left, top, thick, bottom - top);
  if ("right" in map.walls) g.fillRect(right - thick, top, thick, bottom - top);
  if ("top" in map.walls) g.fillRect(left, top, right - left, thick);
  if ("bottom" in map.walls) g.fillRect(left, bottom - thick, right - left, thick);
  for (const [west, south, east, north] of map.solids) g.fillRect(X(west), Y(north), (east - west) * scale, (north - south) * scale);
}

function drawGatherPreviewPath(g, layout, points) {
  if (points.length < 2) return;
  const colors = GATHER_PREVIEW_COLORS;
  drawGatherPreviewLine(g, layout, points, colors.casing, 6);
  drawGatherPreviewLine(g, layout, points, colors.path, 2.5);
  const arrow = (x, y, angle, size) => {
    g.beginPath();
    for (const turn of [0, 2.4, -2.4]) g.lineTo(x + Math.cos(angle + turn) * size, y + Math.sin(angle + turn) * size);
    g.closePath();
    g.strokeStyle = colors.casing;
    g.lineWidth = 3;
    g.stroke();
    g.fillStyle = colors.path;
    g.fill();
  };
  //arrows along the way, far enough apart to follow, and a larger one at the end
  const moves = points.slice(1).map(([x, y], i) => {
    const ax = layout.X(points[i][0]), ay = layout.Y(points[i][1]), bx = layout.X(x), by = layout.Y(y);
    return { x: (ax + bx) / 2, y: (ay + by) / 2, bx, by, length: Math.hypot(bx - ax, by - ay), angle: Math.atan2(by - ay, bx - ax) };
  });
  const spacing = Math.max(80, moves.reduce((sum, move) => sum + move.length, 0) / 14);
  let since = 0, angle = 0;
  for (const move of moves) {
    if (move.length < 0.5) continue;
    angle = move.angle;
    since += move.length;
    if (since > spacing && move.length > 22) {
      arrow(move.x, move.y, angle, 5.5);
      since = 0;
    }
  }
  const end = moves[moves.length - 1];
  arrow(end.bx, end.by, angle, 9);
}

//reach is how far out the spray starts, so it still shows around a character standing on it
function drawGatherPreviewSprinkler(g, x, y, reach) {
  const colors = GATHER_PREVIEW_COLORS;
  for (const [color, width] of [[colors.casing, 5], [colors.sprinkler, 2.5]]) {
    g.strokeStyle = color;
    g.lineWidth = width;
    g.beginPath();
    for (let i = 0; i < 8; i++) {
      const dx = Math.cos((i + 0.5) * Math.PI / 4) * reach, dy = Math.sin((i + 0.5) * Math.PI / 4) * reach;
      g.moveTo(x + dx, y + dy);
      g.lineTo(x + dx * 4 / 3, y + dy * 4 / 3);
    }
    g.stroke();
  }
  drawGatherPreviewDot(g, x, y, 6, colors.sprinkler);
  g.strokeStyle = colors.outline;
  g.lineWidth = 2;
  g.stroke();
}

//the player from above, with the camera's view and the arrow that turns them ahead
function drawGatherPreviewPlayer(g, x, y) {
  const colors = GATHER_PREVIEW_COLORS, tip = -GATHER_PREVIEW_KNOB;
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
  const pixels = { X: (px) => px, Y: (py) => py };
  drawGatherPreviewLine(g, pixels, [[0, -12], [0, tip + 8]], colors.outline, 5);
  drawGatherPreviewLine(g, pixels, [[0, -12], [0, tip + 8]], colors.white, 2);
  g.strokeStyle = colors.outline;
  const shape = (color, draw) => {
    g.fillStyle = color;
    g.beginPath();
    draw();
    g.closePath();
    g.fill();
    g.stroke();
  };
  shape(colors.white, () => { g.moveTo(0, tip - 9); g.lineTo(9, tip + 6); g.lineTo(-9, tip + 6); });
  //backpack behind, shoulders, then head
  shape(colors.pack, () => g.rect(-8, 4, 16, 9));
  shape(colors.white, () => g.rect(-14, -5, 28, 10));
  shape(colors.hair, () => g.arc(0, 0, 7.5, 0, Math.PI * 2));
  g.restore();
}

function drawGatherPreview() {
  const element = (id) => document.getElementById(`gather-preview-${id}`);
  const canvas = element("canvas"), note = element("note"), preview = gatherPreview;
  if (!preview || !document.getElementById("gather-preview").open) return;
  const { map } = preview;
  const setNote = (...parts) => {
    note.textContent = parts.filter(Boolean).join(" ");
    note.hidden = !note.textContent;
  };
  element("map").hidden = !map;
  if (!map) return setNote(preview.note);
  //a tall field has room for its details at the side
  element("map").classList.toggle("tall", map.height > map.width);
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
  //the later loops have no arrows, so the first one stands out
  for (const loop of later) drawGatherPreviewLine(g, layout, loop, GATHER_PREVIEW_COLORS.later, 2);
  drawGatherPreviewWalls(g, layout, map);
  drawGatherPreviewPath(g, layout, points);

  //the start location, joined to where the offset moves the gather
  const [ox, oy] = gatherPreviewOffset();
  const [px, py] = points[0];
  if (ox || oy) {
    const start = [preview.start[0] - ox * preview.studsPerFlower, preview.start[1] - oy * preview.studsPerFlower];
    g.setLineDash([4, 5]);
    drawGatherPreviewLine(g, layout, [start, [px, py]], GATHER_PREVIEW_COLORS.white, 2);
    g.setLineDash([]);
    drawGatherPreviewDot(g, X(start[0]), Y(start[1]), 6, GATHER_PREVIEW_COLORS.outline);
    g.stroke();
  }
  for (const spot of preview.sprinklers) {
    const [x, y] = gatherPreviewInside(spot, map);
    drawGatherPreviewSprinkler(g, X(x), Y(y), Math.hypot(x - px, y - py) * layout.scale < 8 ? 18 : 9);
  }
  drawGatherPreviewPlayer(g, X(px), Y(py));
  element("hives").setAttribute("transform", `rotate(${{ top: 0, right: 90, bottom: 180, left: 270 }[map.hives]})`);

  //details
  const flowers = (studs) => Math.round(Math.abs(studs) / preview.studsPerFlower);
  const way = (amount, back, forward) => (amount < 0 ? back : forward);
  const turns = gatherPreviewTurns();
  const facing = !turns ? "As you land" : Math.abs(turns) === 4 ? "Turned around" : `${Math.abs(turns) * 45}° ${way(turns, "right", "left")}`;
  const offset = [ox && `${Math.abs(ox)} ${way(ox, "left", "right")}`, oy && `${Math.abs(oy)} ${way(oy, "down", "up")}`].filter(Boolean).join(", ") || "None";
  //the loop the gather keeps repeating, which is the first one unless a wall lines it up somewhere else
  const repeated = drift || !later.length ? points : later[0];
  let covers = "", onField = "";
  if (points.length > 1) {
    const span = (axis) => flowers(repeated.reduce((max, p) => Math.max(max, p[axis]), -Infinity) - repeated.reduce((min, p) => Math.min(min, p[axis]), Infinity));
    covers = `${span(0)} × ${span(1)} flowers`;
    let inside = 0, total = 0;
    for (let i = 1; i < repeated.length; i++) {
      const [[ax, ay], [bx, by]] = [repeated[i - 1], repeated[i]];
      const length = Math.hypot(bx - ax, by - ay), steps = Math.ceil(length);
      for (let t = 0.5 / steps; t < 1; t += 1 / steps) {
        if (Math.abs(ax + (bx - ax) * t) <= map.width / 2 && Math.abs(ay + (by - ay) * t) <= map.height / 2) inside += length / steps;
      }
      total += length;
    }
    onField = total ? `${Math.round(inside / total * 100)}% of the path` : "";
  }
  const values = { facing, offset, loop: covers && `${preview.seconds} s at ${preview.movespeed} move speed`, covers, "on-field": onField };
  for (const [id, text] of Object.entries(values)) {
    element(id).textContent = text;
    element(id).closest("div").hidden = !text;
  }
  element("reset").disabled = !ox && !oy;
  const shifts = drift ? [[drift[0], "left", "right"], [drift[1], "down", "up"]].filter(([studs]) => flowers(studs)) : [];
  const shift = shifts.map(([studs, ...ways], i) => `${flowers(studs)}${i ? "" : " flowers"} ${way(studs, ...ways)}`).join(" and ");
  setNote(preview.note, blocked && "A wall stops part of this path.",
    shift && `Each loop shifts ${shift}, so the path drifts away unless something this map doesn't show stops it.`);
  const hives = { top: "ahead of", bottom: "behind", left: "to the left of", right: "to the right of" }[map.hives];
  canvas.setAttribute("aria-label", `Map of the ${preview.field} field as you land, with the hives ${hives} you. Facing: ${facing}. Sprinkler offset: ${offset}.${covers && ` The path covers ${covers}, with ${onField} on the field.`}`);
}

//move the sprinkler offset to the given flowers; the drawing follows right away and the macro's version replaces it after a save
function setGatherPreviewOffset(x, y) {
  const [ox, oy] = gatherPreviewOffset();
  const [nx, ny] = [x, y].map((v) => Math.round(v / GATHER_PREVIEW_STEP) * GATHER_PREVIEW_STEP);
  document.getElementById("sprinkler_offset_x").value = nx;
  document.getElementById("sprinkler_offset_y").value = ny;
  const { start, sprinklers, studsPerFlower } = gatherPreview;
  const shift = ([px, py]) => [px + (nx - ox) * studsPerFlower, py + (ny - oy) * studsPerFlower];
  gatherPreview = { ...gatherPreview, start: shift(start), sprinklers: sprinklers.map(shift) };
  drawGatherPreview();
}

//turn the camera setting to this many eighths left (right is negative), going around past a half turn
function setGatherPreviewTurns(turns) {
  const wrapped = turns > 4 ? turns - 8 : turns < -4 ? turns + 8 : turns;
  setDropdownValue(document.getElementById("turn"), wrapped > 0 ? "left" : wrapped < 0 ? "right" : "none");
  if (wrapped) setDropdownValue(document.getElementById("turn_times"), Math.abs(wrapped));
  drawGatherPreview();
}

function setupGatherPreview() {
  const canvas = document.getElementById("gather-preview-canvas");
  //what the pointer would drag: the character ("move") or the arrow ahead of them ("turn")
  const grabAt = (event) => {
    if (!gatherPreview?.map) return null;
    const layout = gatherPreviewLayout(canvas, gatherPreview);
    const start = gatherPreviewInside(gatherPreview.start, gatherPreview.map);
    const dx = event.offsetX - layout.X(start[0]), dy = event.offsetY - layout.Y(start[1]);
    const angle = gatherPreviewTurns() * Math.PI / 4;
    const onArrow = Math.hypot(dx + Math.sin(angle) * GATHER_PREVIEW_KNOB, dy + Math.cos(angle) * GATHER_PREVIEW_KNOB) <= 15;
    if (!onArrow && Math.hypot(dx, dy) > 19) return null;
    return { turning: onArrow, layout, start, from: layout.toField(event.offsetX, event.offsetY), offset: gatherPreviewOffset() };
  };
  canvas.addEventListener("pointerdown", (event) => {
    gatherPreviewDrag = grabAt(event);
    if (!gatherPreviewDrag) return;
    event.preventDefault();
    canvas.focus();
    canvas.setPointerCapture(event.pointerId);
    canvas.classList.add("dragging");
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!gatherPreviewDrag) return canvas.classList.toggle("grabbable", Boolean(grabAt(event)));
    const { turning, layout, start, from, offset } = gatherPreviewDrag;
    const [x, y] = layout.toField(event.offsetX, event.offsetY);
    if (!turning) {
      setGatherPreviewOffset(offset[0] + (x - from[0]) / gatherPreview.studsPerFlower, offset[1] + (y - from[1]) / gatherPreview.studsPerFlower);
    } else if (Math.hypot(x - start[0], y - start[1]) * layout.scale >= 8) {
      setGatherPreviewTurns(Math.round(Math.atan2(start[0] - x, y - start[1]) / (Math.PI / 4)));
    }
  });
  canvas.addEventListener("lostpointercapture", () => {
    gatherPreviewDrag = null;
    canvas.classList.remove("dragging");
    saveField();
  });
  const moveBy = (x, y) => {
    const [ox, oy] = gatherPreviewOffset();
    setGatherPreviewOffset(ox + x * GATHER_PREVIEW_STEP, oy + y * GATHER_PREVIEW_STEP);
  };
  const turnBy = (eighths) => setGatherPreviewTurns(gatherPreviewTurns() + eighths);
  //comma and period also turn the camera in the game
  const keys = {
    ArrowLeft: () => moveBy(-1, 0), ArrowRight: () => moveBy(1, 0), ArrowUp: () => moveBy(0, 1), ArrowDown: () => moveBy(0, -1),
    ",": () => turnBy(1), ".": () => turnBy(-1),
  };
  canvas.addEventListener("keydown", (event) => {
    if (!keys[event.key] || !gatherPreview?.map || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    keys[event.key]();
    saveField();
  });
  const buttons = { "turn-left": keys[","], "turn-right": keys["."], reset: () => setGatherPreviewOffset(0, 0) };
  for (const [id, change] of Object.entries(buttons)) {
    document.getElementById(`gather-preview-${id}`).addEventListener("click", () => {
      change();
      saveField();
    });
  }
  document.getElementById("gather-preview").addEventListener("toggle", refreshGatherPreview);
  //the width comes back when the user returns to this tab, where other settings may have changed the preview
  new ResizeObserver(() => {
    drawGatherPreview();
    refreshGatherPreview();
  }).observe(document.getElementById("gather-preview-content"));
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
