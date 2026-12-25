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
  "pattern_compare",
  "pattern_candidates",
];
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
  //comparing patterns is a choice for the whole gather, so switching patterns doesn't change it
  delete presets[pattern].pattern_compare;
  delete presets[pattern].pattern_candidates;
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
  const candidates = document.getElementById("pattern_candidates");
  const chosen = getDropdownValue(candidates);
  setDropdownData("pattern_candidates", gatherPatterns.filter((pattern) =>
    supportsField(pattern) && (!isHidden(pattern) || chosen.includes(pattern.value.toLowerCase()))));
  setDropdownValue(candidates, chosen);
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

function updateGatherPatternUI() {
  const pattern = getSelectedGatherPattern();
  const field = getSelectedGatherField();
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
  document.getElementById("pattern_candidates").closest("form").style.display =
    getInputValue("pattern_compare") === "auto" ? "flex" : "none";
  showPatternResults();
}

async function showPatternResults() {
  const box = document.getElementById("pattern-results");
  if (!box) return;
  const field = getSelectedGatherField();
  const rows = (await eel.getPatternResults(field)()) || [];
  //another field was selected while this one loaded
  if (field !== getSelectedGatherField()) return;
  if (!rows.length) {
    box.innerHTML = getInputValue("pattern_compare") === "off" ? "" : `
      <p>No trips recorded in this field yet. A trip counts when it starts at the hive with an empty bag, ends on its time or backpack limit and turns the pollen into honey.</p>`;
    return;
  }
  const labels = new Map(gatherPatterns.map((pattern) => [pattern.value.toLowerCase(), pattern.label]));
  box.innerHTML = `
    <div class="bond-calc-table-wrap">
      <table class="bond-calc-table">
        <thead><tr><th>Pattern</th><th>Size</th><th>Width</th><th>Honey per minute</th><th>Trip length</th><th>Trips</th></tr></thead>
        <tbody>${rows.map((row) => `
          <tr>
            <td>${escapeHtml(labels.get(row.pattern) || row.pattern)}</td>
            <td>${escapeHtml(row.size.toUpperCase())}</td>
            <td>${escapeHtml(row.width)}</td>
            <td>${formatCompactHoney(row.honey_per_minute)}</td>
            <td>${row.minutes} min</td>
            <td>${row.trips}</td>
          </tr>`).join("")}</tbody>
      </table>
    </div>
    <button id="clear-pattern-results" class="import-export-button">Clear Results</button>`;
}

$("#tabs-placeholder").on("click", "#gather-tab", showPatternResults);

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
  .on("click", "#clear-pattern-results", async (event) => {
    event.preventDefault();
    const field = getSelectedGatherField();
    if (!confirm(`Clear every pattern result for ${field}?`)) return;
    try {
      await eel.clearPatternResults(field)();
    } catch (error) {
      alert(`The results were not cleared: ${error?.errorText || error}`);
    }
    showPatternResults();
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
