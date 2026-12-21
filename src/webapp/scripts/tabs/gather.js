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

function getFuzzyAITokenState() {
  const preferred = parseFuzzyAITokenList(
    document.getElementById("fuzzy_ai_preferred_tokens")?.value || ""
  );
  const ignored = new Set(
    parseFuzzyAITokenList(document.getElementById("fuzzy_ai_ignored_tokens")?.value || "")
  );
  const tokenNames = fuzzyAITokenNames;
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

function renderFuzzyAITokenList() {
  const container = document.getElementById("fuzzy-ai-token-list");
  if (!container) return;

  const tokenState = getFuzzyAITokenState();
  container.innerHTML = tokenState
    .map(
      (token, index) => `
        <div class="fuzzy-ai-token-row" data-token="${token.name}" draggable="true" style="display:flex; align-items:center; justify-content:space-between; gap:0.75rem; padding:0.45rem 0; border-bottom:1px solid rgba(255,255,255,0.08);">
          <label style="display:flex; align-items:center; gap:0.5rem; flex:1;">
            <span class="fuzzy-ai-token-drag-handle" title="Drag to reorder" style="cursor:grab; user-select:none; opacity:0.75;">::</span>
            <input type="checkbox" class="fuzzy-ai-token-enabled" ${token.enabled ? "checked" : ""}>
            <span>${index + 1}. ${token.name}</span>
          </label>
          <div style="display:flex; gap:0.35rem;">
            <button class="import-export-button fuzzy-ai-token-up" ${index === 0 ? "disabled" : ""}>Up</button>
            <button class="import-export-button fuzzy-ai-token-down" ${index === tokenState.length - 1 ? "disabled" : ""}>Down</button>
          </div>
        </div>
      `
    )
    .join("");
}

function getFuzzyAITokenDragAfterElement(container, y) {
  const rows = Array.from(
    container.querySelectorAll(".fuzzy-ai-token-row:not(.dragging)")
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
  const rows = Array.from(document.querySelectorAll(".fuzzy-ai-token-row"));
  rows.forEach((row, index) => {
    const tokenLabel = row.querySelector("label span:last-child");
    if (tokenLabel) tokenLabel.textContent = `${index + 1}. ${row.dataset.token}`;
    const upButton = row.querySelector(".fuzzy-ai-token-up");
    const downButton = row.querySelector(".fuzzy-ai-token-down");
    if (upButton) upButton.disabled = index === 0;
    if (downButton) downButton.disabled = index === rows.length - 1;
  });
}

async function saveFuzzyAITokenPopup() {
  const rows = Array.from(document.querySelectorAll(".fuzzy-ai-token-row"));
  const preferred = [];
  const ignored = [];

  rows.forEach((row) => {
    const token = row.dataset.token;
    const enabled = row.querySelector(".fuzzy-ai-token-enabled")?.checked;
    if (enabled) preferred.push(token);
    else ignored.push(token);
  });

  const fieldDropdown = document.getElementById("field");
  const fieldName = fieldDropdown ? getDropdownValue(fieldDropdown) : "";
  if (!fieldName) return;

  await eel.saveFuzzyAITokenRanking(fieldName, {
    preferred_tokens: preferred.join(","),
    ignored_tokens: ignored.join(","),
  })();
}

async function openFuzzyAITokenPopup() {
  const fieldDropdown = document.getElementById("field");
  const fieldName = fieldDropdown ? getDropdownValue(fieldDropdown) : "";
  if (fieldName) {
    const ranking = await eel.loadFuzzyAITokenRanking(fieldName)();
    const preferredInput = document.getElementById("fuzzy_ai_preferred_tokens");
    const ignoredInput = document.getElementById("fuzzy_ai_ignored_tokens");
    if (preferredInput) preferredInput.value = ranking.preferred_tokens || "";
    if (ignoredInput) ignoredInput.value = ranking.ignored_tokens || "";
  }
  renderFuzzyAITokenList();
  const modal = document.getElementById("fuzzy-ai-token-modal");
  if (modal) modal.style.display = "flex";
}

function closeFuzzyAITokenPopup() {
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

async function loadGatherPatterns() {
  gatherPatterns = await eel.getPatterns()();
  hiddenGatherPatterns = (await loadAllSettings()).hidden_patterns || [];
  gatherPatternMetadata = {};
  gatherPatterns.forEach((pattern) => {
    gatherPatternMetadata[pattern.value || pattern.name || pattern] = pattern;
  });
}

// Hidden patterns (Config > Other Settings) are left out, except the one the field already uses.
function showGatherPatternOptions(currentShape) {
  const current = String(currentShape || "").toLowerCase();
  const isHidden = (pattern) =>
    hiddenGatherPatterns.includes(pattern.value.toLowerCase()) && pattern.value.toLowerCase() !== current;
  const field = String(getSelectedGatherField()).toLowerCase().replaceAll("_", " ");
  const supportsField = (pattern) =>
    pattern.supported_fields == null || pattern.supported_fields.includes(field);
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
Field preview: the start location range, the sprinklers and one loop of the pattern, in studs from the
field center (x right, y up, as the camera faces on landing). The macro works out every position.
*/
let gatherPreview = null;
let gatherPreviewTimer = null;
let gatherPreviewRequest = 0;
let gatherPreviewDrag = null;
const GATHER_PREVIEW_STEP = 0.5; //flowers per arrow key press and drag snap

function refreshGatherPreview() {
  clearTimeout(gatherPreviewTimer);
  gatherPreviewTimer = setTimeout(async () => {
    const request = ++gatherPreviewRequest;
    let preview;
    try {
      preview = await eel.getGatherPreview(getSelectedGatherField(), getGatherFieldDataFromInputs())();
    } catch (error) {
      preview = { half: null, note: `The preview could not load: ${error?.errorText || error}` };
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

//screen transform fitting the start range, the path and the sprinklers with some room around them
function gatherPreviewLayout(canvas, preview) {
  const [hw, hh] = preview.half;
  const xs = [-hw, hw, preview.start[0]];
  const ys = [-hh, hh, preview.start[1]];
  for (const p of preview.path) { xs.push(p[0]); ys.push(p[1]); }
  for (const p of preview.sprinklers) { xs.push(p[0]); ys.push(p[1]); }
  const pad = 8;
  const [rawMinX, rawMaxX] = gatherPreviewRange(xs);
  const [rawMinY, rawMaxY] = gatherPreviewRange(ys);
  const minX = rawMinX - pad, maxX = rawMaxX + pad;
  const minY = rawMinY - pad, maxY = rawMaxY + pad;
  const width = canvas.clientWidth;
  const height = Math.max(220, Math.min(420, width * (maxY - minY) / (maxX - minX)));
  const scale = Math.min(width / (maxX - minX), height / (maxY - minY));
  const cx = width / 2 - ((minX + maxX) / 2) * scale;
  const cy = height / 2 + ((minY + maxY) / 2) * scale;
  return { height, scale, X: (x) => cx + x * scale, Y: (y) => cy - y * scale, toField: (px, py) => [(px - cx) / scale, (cy - py) / scale] };
}

function drawGatherPreview() {
  const canvas = document.getElementById("gather-preview-canvas");
  const note = document.getElementById("gather-preview-note");
  const summary = document.getElementById("gather-preview-summary");
  const reset = document.getElementById("gather-preview-reset");
  const legend = document.querySelector(".gather-preview-legend");
  const preview = gatherPreview;
  if (!canvas || !preview) return;
  note.textContent = preview.note || "";
  note.hidden = !preview.note;
  const hasMap = Boolean(preview.half);
  canvas.hidden = legend.hidden = summary.hidden = reset.hidden = !hasMap;
  if (!hasMap || !canvas.clientWidth) return;

  const style = getComputedStyle(document.documentElement);
  const color = (name) => style.getPropertyValue(name).trim();
  const primaryRgb = color("--primary-rgb");
  //the map holds still while the sprinkler is dragged, so it doesn't slide under the pointer
  const layout = gatherPreviewDrag?.layout || gatherPreviewLayout(canvas, preview);
  const { X, Y, scale } = layout;
  const dpr = window.devicePixelRatio || 1;
  canvas.style.height = `${layout.height}px`;
  canvas.width = Math.round(canvas.clientWidth * dpr);
  canvas.height = Math.round(layout.height * dpr);
  const g = canvas.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, canvas.clientWidth, layout.height);

  //flower grid, every 5 flowers out from the center
  const gridStep = 5 * preview.studsPerFlower * scale;
  g.strokeStyle = color("--border");
  g.lineWidth = 1;
  g.beginPath();
  for (let x = X(0) % gridStep; x < canvas.clientWidth; x += gridStep) { g.moveTo(Math.round(x) + 0.5, 0); g.lineTo(Math.round(x) + 0.5, layout.height); }
  for (let y = Y(0) % gridStep; y < layout.height; y += gridStep) { g.moveTo(0, Math.round(y) + 0.5); g.lineTo(canvas.clientWidth, Math.round(y) + 0.5); }
  g.stroke();

  //start location range
  const [hw, hh] = preview.half;
  g.fillStyle = `rgba(${primaryRgb}, 0.07)`;
  g.fillRect(X(-hw), Y(hh), 2 * hw * scale, 2 * hh * scale);
  g.setLineDash([6, 5]);
  g.strokeStyle = `rgba(${primaryRgb}, 0.6)`;
  g.strokeRect(X(-hw), Y(hh), 2 * hw * scale, 2 * hh * scale);
  g.setLineDash([]);

  //camera forward
  g.fillStyle = color("--text-dim");
  g.font = `600 12px ${color("--font-ui") || "sans-serif"}`;
  g.textAlign = "left";
  g.fillText("▲ Camera forward", 10, 20);

  //pattern path, with a dot where it starts and an arrow where it ends
  const path = preview.path;
  if (path.length > 1) {
    g.strokeStyle = color("--primary");
    g.lineWidth = 2;
    g.lineJoin = g.lineCap = "round";
    g.beginPath();
    path.forEach((p, i) => (i ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1]))));
    g.stroke();
    const [a, b] = [path[path.length - 2], path[path.length - 1]];
    const angle = Math.atan2(-(b[1] - a[1]), b[0] - a[0]);
    g.fillStyle = color("--primary");
    g.beginPath();
    g.moveTo(X(b[0]) + Math.cos(angle) * 7, Y(b[1]) + Math.sin(angle) * 7);
    g.lineTo(X(b[0]) + Math.cos(angle + 2.5) * 7, Y(b[1]) + Math.sin(angle + 2.5) * 7);
    g.lineTo(X(b[0]) + Math.cos(angle - 2.5) * 7, Y(b[1]) + Math.sin(angle - 2.5) * 7);
    g.fill();
  }

  //start location before the offset
  const [sx, sy] = gatherPreviewStartLocation(preview);
  g.strokeStyle = color("--text-main");
  g.lineWidth = 1.5;
  g.beginPath();
  g.arc(X(sx), Y(sy), 5, 0, Math.PI * 2);
  g.stroke();

  //sprinklers
  const sprinklerColor = "#5ec8f2";
  for (const [x, y] of preview.sprinklers) {
    g.fillStyle = sprinklerColor;
    g.strokeStyle = color("--surface");
    g.lineWidth = 2;
    g.beginPath();
    g.arc(X(x), Y(y), 7, 0, Math.PI * 2);
    g.fill();
    g.stroke();
  }
  //the drag handle: where the player stands to place the sprinkler and start the pattern
  g.strokeStyle = sprinklerColor;
  g.lineWidth = 2;
  g.beginPath();
  g.arc(X(preview.start[0]), Y(preview.start[1]), 11, 0, Math.PI * 2);
  g.stroke();

  const [ox, oy] = gatherPreviewOffset();
  const flowers = (studs) => Math.round(studs / preview.studsPerFlower);
  const [pathMinX, pathMaxX] = path.length > 1 ? gatherPreviewRange(path.map((p) => p[0])) : [0, 0];
  const [pathMinY, pathMaxY] = path.length > 1 ? gatherPreviewRange(path.map((p) => p[1])) : [0, 0];
  const offsetText = ox || oy
    ? `Gather starts ${Math.abs(ox)} flowers ${ox < 0 ? "left" : "right"} and ${Math.abs(oy)} flowers ${oy < 0 ? "down" : "up"} from the start location.`
    : "Gather starts on the start location.";
  const loopText = path.length > 1
    ? ` One loop takes about ${preview.seconds} s at ${preview.movespeed} move speed and spans ${flowers(pathMaxX - pathMinX)} flowers across by ${flowers(pathMaxY - pathMinY)} up and down.`
    : "";
  summary.textContent = offsetText + loopText;
  canvas.setAttribute("aria-label", `Field preview of ${preview.field}. ${summary.textContent}`);
  reset.disabled = !ox && !oy;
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
  if (gatherPreview?.half) {
    const dx = (nx - ox) * gatherPreview.studsPerFlower, dy = (ny - oy) * gatherPreview.studsPerFlower;
    const shift = (p) => [p[0] + dx, p[1] + dy];
    const nextStart = shift(gatherPreview.start);
    const mode = gatherPreview.sprinklerMode;
    const nextSprinklers = mode?.count > 1 && mode?.spacing > 0
      ? gatherPreviewClampedSprinklers(mode.count, mode.spacing, gatherPreview.half, nextStart)
      : gatherPreview.sprinklers.map(shift);
    gatherPreview = { ...gatherPreview, start: nextStart, path: gatherPreview.path.map(shift), sprinklers: nextSprinklers };
    drawGatherPreview();
  }
  if (save) saveField();
}

function setupGatherPreview() {
  const canvas = document.getElementById("gather-preview-canvas");
  if (!canvas) return;
  const pointerAt = (event) => {
    const box = canvas.getBoundingClientRect();
    const layout = gatherPreviewDrag?.layout || gatherPreviewLayout(canvas, gatherPreview);
    return layout.toField(event.clientX - box.left, event.clientY - box.top);
  };
  const nearHandle = (event) => {
    if (!gatherPreview?.half) return false;
    const [x, y] = pointerAt(event);
    const scale = gatherPreviewLayout(canvas, gatherPreview).scale;
    return Math.hypot(x - gatherPreview.start[0], y - gatherPreview.start[1]) * scale <= 16;
  };
  canvas.addEventListener("pointerdown", (event) => {
    if (!nearHandle(event)) return;
    event.preventDefault();
    canvas.focus();
    canvas.setPointerCapture(event.pointerId);
    const [x, y] = pointerAt(event);
    gatherPreviewDrag = {
      grab: [x - gatherPreview.start[0], y - gatherPreview.start[1]],
      origin: gatherPreviewStartLocation(gatherPreview),
      layout: gatherPreviewLayout(canvas, gatherPreview),
    };
    canvas.classList.add("dragging");
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!gatherPreviewDrag) {
      canvas.classList.toggle("grabbable", nearHandle(event));
      return;
    }
    const [x, y] = pointerAt(event);
    const { grab, origin } = gatherPreviewDrag;
    const per = gatherPreview.studsPerFlower;
    setGatherPreviewOffset((x - grab[0] - origin[0]) / per, (y - grab[1] - origin[1]) / per, false);
  });
  const endDrag = () => {
    if (!gatherPreviewDrag) return;
    gatherPreviewDrag = null;
    canvas.classList.remove("dragging");
    drawGatherPreview();
    saveField();
  };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("keydown", (event) => {
    const moves = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] };
    const move = moves[event.key];
    if (!move || !gatherPreview?.half) return;
    event.preventDefault();
    const [ox, oy] = gatherPreviewOffset();
    setGatherPreviewOffset(ox + move[0] * GATHER_PREVIEW_STEP, oy + move[1] * GATHER_PREVIEW_STEP, true);
  });
  document.getElementById("gather-preview-reset").addEventListener("click", () => setGatherPreviewOffset(0, 0, true));
  //observe the card rather than canvas so an unmapped/error hidden canvas still refreshes on tab return
  const container = canvas.closest(".gather-preview") || canvas;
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
  //save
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
    //scroll back to top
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

    // Create a file input to select pattern .py files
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

    // Get the currently selected field name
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

    // Get the currently selected field name
    const fieldDropdown = document.getElementById("field");
    const currentFieldName = getDropdownValue(fieldDropdown);

    if (!currentFieldName) {
      alert("Please select a field first.");
      return;
    }

    try {
      // Call the export function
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

        // Copy to clipboard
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

    // Get the currently selected field name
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
    // Hide the import modal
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
      // Call the import function
      const result = await eel.importFieldSettings(currentFieldName, jsonSettings, fieldNo - 1)();

      if (result && result.success) {
        await loadGatherEntryInputs();
        // Hide the modal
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
    closeFuzzyAITokenPopup();
  })
  .on("click", "#select-all-fuzzy-ai-tokens-button, #select-none-fuzzy-ai-tokens-button", function(event) {
    event.preventDefault();
    const checked = event.currentTarget.id === "select-all-fuzzy-ai-tokens-button";
    document.querySelectorAll(".fuzzy-ai-token-enabled").forEach((box) => {
      box.checked = checked;
    });
  })
  .on("click", "#fuzzy-ai-token-modal", function(event) {
    if (event.target === this) {
      closeFuzzyAITokenPopup();
    }
  })
  .on("dragstart", ".fuzzy-ai-token-row", function(event) {
    event.currentTarget.classList.add("dragging");
    event.currentTarget.style.opacity = "0.45";
    if (event.originalEvent?.dataTransfer) {
      event.originalEvent.dataTransfer.effectAllowed = "move";
      event.originalEvent.dataTransfer.setData("text/plain", event.currentTarget.dataset.token || "");
    }
  })
  .on("dragend", ".fuzzy-ai-token-row", function(event) {
    event.currentTarget.classList.remove("dragging");
    event.currentTarget.style.opacity = "";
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
  .on("click", ".fuzzy-ai-token-up", function(event) {
    event.preventDefault();
    const row = event.currentTarget.closest(".fuzzy-ai-token-row");
    const previous = row?.previousElementSibling;
    if (row && previous) {
      row.parentElement.insertBefore(row, previous);
      renderFuzzyAITokenListFromRows();
    }
  })
  .on("click", ".fuzzy-ai-token-down", function(event) {
    event.preventDefault();
    const row = event.currentTarget.closest(".fuzzy-ai-token-row");
    const next = row?.nextElementSibling;
    if (row && next) {
      row.parentElement.insertBefore(next, row);
      renderFuzzyAITokenListFromRows();
    }
  })
  .on("click", "#import-modal", function(event) {
    // Close modal when clicking outside the modal content
    if (event.target === this) {
      $(this).hide();
    }
  });
