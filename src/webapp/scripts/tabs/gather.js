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
  "low_backpack_reset",
  "low_backpack_reset_percentage",
  "infinite_gather",
  "return",
  "use_whirlwig_fallback",
  "start_location",
  "distance",
  "sprinkler_offset_x",
  "sprinkler_offset_y",
  "spread_sprinklers",
  "sprinkler_spacing",
  "goo",
  "goo_interval",
  "pine_dupe_detection",
  "red_ai_stand_on_targets",
  "red_ai_precision_stacks",
  "red_ai_precision_seconds",
  "red_ai_purple_only",
  "red_ai_star_refresh",
  "red_ai_star_purple",
  "red_ai_star_marks",
  "blue_ai_bubble_bloat",
];
let activeGatherFieldData = {};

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

const AI_PATTERNS = ["fuzzy_ai_gather", "red_ai_gather", "blue_ai_gather", "white_ai_gather", "blooms_ai"];

function setActiveGatherFieldData(fieldData) {
  activeGatherFieldData = normalizeGatherFieldData(fieldData);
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

// The AI patterns that pick up tokens, and which hive color's token order each one uses. "all" goes by the color picked in the popup.
const AI_TOKEN_ORDERS = {
  fuzzy_ai_gather: "all",
  blue_ai_gather: "all",
  red_ai_gather: "red",
  white_ai_gather: "white",
};

// Red AI and White AI play these themselves, whatever their token list says, so their popup hides them
const PLAYED_TARGETS = ["Activated Target", "Unactivated Target", "Fully Collected Target", "Precise Mark Target"];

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

function getFuzzyAILootState(fieldName) {
  const loot = lootTokens(fieldName);
  return getFuzzyAITokenState({
    preferred_tokens: loot.join(","),
    ignored_tokens: fuzzyAITokenNames.filter((token) => !loot.includes(token)).join(","),
  });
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
  for (const action of ["save", "loot-only", "select-all", "select-none"]) {
    const button = document.getElementById(`${action}-fuzzy-ai-tokens-button`);
    if (button) button.disabled = Boolean(pending);
  }
}

async function showFuzzyAITokenColor(color, lootOnly = false) {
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
      color = selectedPatternHive() || settings[hiveColorSetting()];
    }
    if (!fuzzyAITokenOwner) return;
    return await renderFuzzyAITokenColor(color, seq, lootOnly);
  } catch (error) {
    if (seq !== fuzzyAITokenRenderSeq) return;
    if (opening) fuzzyAITokenOwner = null;
    console.error("Failed to load token settings:", error);
    alert(opening
      ? "Could not load the saved token settings. Please try opening the token list again."
      : "Could not update the token list, so it was not changed. Please try again.");
  } finally {
    if (seq === fuzzyAITokenRenderSeq) setFuzzyAITokenPending(null);
  }
}

async function renderFuzzyAITokenColor(color, seq, lootOnly) {
  const list = document.getElementById("fuzzy-ai-token-list");
  if (!list) return;
  const hive = HIVE_NAMES[color] ? color : "all";
  const shown = fuzzyAITokenDrafts[list.dataset.hive];
  if (shown) shown.tokens = readTokenRows(list);

  // clicking the colour that is already picked goes back to its preset
  const reset = !lootOnly && hive !== "all" && hive === list.dataset.hive;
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
    lootOnly ? getFuzzyAILootState(fieldName)
      : reset ? getFuzzyAITokenState(preset)
      : draft ? draft.tokens
      : getFuzzyAITokenState(ranking),
    { ...TOKEN_GROUPS, ...LOOT_GROUP },
    hive,
    () => seq !== fuzzyAITokenRenderSeq
  );
  if (!rendered || seq !== fuzzyAITokenRenderSeq) return;
  const tokens = readTokenRows(list);
  if (!draft) {
    fuzzyAITokenDrafts[hive] = { tokens, saved: JSON.stringify(tokens) };
  } else if (reset || lootOnly) {
    draft.tokens = tokens;
  }
  return seq;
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
  if (!selectedPatternHive()) await eel.saveDictProfileSettings({ [hiveColorSetting()]: currentHive }, profile)();
}

// Red AI and White AI always use their own hive's order. The others use the hive color picked in the popup.
function selectedPatternHive() {
  const hive = AI_TOKEN_ORDERS[getSelectedGatherPattern()];
  return hive === "all" ? undefined : hive;
}

// Blue AI has its own color, so it starts on the blue order without changing Mixed AI's.
function hiveColorSetting() {
  return getSelectedGatherPattern() === "blue_ai_gather" ? "blue_ai_token_hive_color" : "ai_token_hive_color";
}

async function openFuzzyAITokenPopup() {
  if (fuzzyAITokenPending === "saving") return;
  const list = document.getElementById("fuzzy-ai-token-list");
  if (!list) return;
  const patternHive = selectedPatternHive();
  fuzzyAITokenOwner = null;
  fuzzyAITokenDrafts = {};
  delete list.dataset.hive;
  list.switchHive = showFuzzyAITokenColor;
  list.hiddenTokens = patternHive ? PLAYED_TARGETS : [];
  document.querySelectorAll("#fuzzy-ai-token-modal .token-colors button").forEach((button) => {
    button.hidden = Boolean(patternHive) && button.dataset.hive !== patternHive;
  });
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

// The patterns to list for one or more fields, and the one to select. The macro runs Mixed AI in place of a color's AI
// pattern that doesn't fit the field, so that is selected instead. Other misfits stay listed with a note.
// anyField: Show Disabled Patterns is on, so every pattern runs in every field.
function patternChoices(patterns, fields, current, anyField) {
  const names = fields.map((field) => String(field).toLowerCase().replaceAll("_", " "));
  const supported = (pattern) =>
    anyField || pattern.supported_fields == null || pattern.supported_fields.some((field) => names.includes(field));
  const isCurrent = (pattern) => pattern.value.toLowerCase() === String(current || "").toLowerCase();
  const chosen = patterns.find(isCurrent);
  if (chosen && !supported(chosen) && chosen.value in AI_TOKEN_ORDERS) current = "fuzzy_ai_gather";
  return {
    selected: current,
    options: patterns
      .filter((pattern) => supported(pattern) || isCurrent(pattern))
      .map((pattern) => supported(pattern) ? pattern : {
        ...pattern,
        label: `${pattern.label || pattern.name} (unavailable here; uses e_lol)`,
      }),
  };
}

// Hidden patterns (Config > Appearance) are left out, except the one the field already uses.
// So are patterns made for other fields, unless Show Disabled Patterns is on, which also lets them run here.
// Returns the pattern to select.
function showGatherPatternOptions(currentShape) {
  const { selected, options } = patternChoices(
    gatherPatterns, [getSelectedGatherField()], currentShape, showDisabledGatherPatterns);
  setDropdownData("shape", options.filter((pattern) =>
    !hiddenGatherPatterns.includes(pattern.value.toLowerCase()) ||
    pattern.value.toLowerCase() === String(selected || "").toLowerCase()));
  return selected;
}

// The pattern to save with an edit to another setting. While the page shows Mixed AI in place of a color's AI pattern,
// the entry keeps that pattern, for when it fits the field again or Show Disabled Patterns is on.
function gatherPatternToSave(shown) {
  const saved = activeGatherFieldData.shape;
  const { selected } = patternChoices(gatherPatterns, [getSelectedGatherField()], saved, showDisabledGatherPatterns);
  return saved && selected === shown ? saved : shown;
}

function getSelectedGatherField() {
  const fieldDropdown = document.getElementById("field");
  if (!fieldDropdown) return "";
  return getDropdownValue(fieldDropdown);
}

const supportsGatherField = (pattern, field) =>
  showDisabledGatherPatterns || pattern.supported_fields == null ||
  pattern.supported_fields.includes(String(field).toLowerCase().replaceAll("_", " "));

// Dim the settings the pattern doesn't read. They still save, for when another pattern is picked.
function dimUnusedPatternSettings(shape, field) {
  const find = (value) => gatherPatterns.find((x) => x.value.toLowerCase() === value.toLowerCase());
  let pattern = find(shape);
  // a pattern that can't run in this field is replaced by e_lol
  if (pattern && !supportsGatherField(pattern, field)) pattern = find("e_lol");
  for (const id of ["size", "width", "alignment", "repetitions", "invert_lr", "invert_fb"]) {
    const form = document.getElementById(id).closest("form");
    if (!form.querySelector(".unused-note")) {
      form.querySelector("p").insertAdjacentHTML("afterend", '<small class="unused-note">Not used by this pattern</small>');
    }
    form.classList.toggle("unused-setting", Boolean(pattern?.unused_settings?.includes(id)));
  }
}

function updateGatherPatternUI() {
  const pattern = getSelectedGatherPattern();
  const field = getSelectedGatherField();
  dimUnusedPatternSettings(pattern, field);
  const fuzzySection = document.getElementById("fuzzy-ai-gather-section");
  const description = document.getElementById("gather-pattern-metadata");
  const picksTokens = pattern in AI_TOKEN_ORDERS;
  const isHiveHubGather = pattern === "hive_hub" || field === "hive hub";

  if (fuzzySection) {
    fuzzySection.style.display = picksTokens ? "block" : "none";
  }
  const redAISection = document.getElementById("red-ai-section");
  if (redAISection) {
    redAISection.style.display = pattern === "red_ai_gather" ? "block" : "none";
  }
  const blueAISection = document.getElementById("blue-ai-section");
  if (blueAISection) {
    blueAISection.style.display = pattern === "blue_ai_gather" ? "block" : "none";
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
  document.querySelector('#gather-sections [data-section="ai-tokens"]').hidden = !picksTokens;
  document.querySelector('#gather-sections [data-section="red-ai"]').hidden = pattern !== "red_ai_gather";
  document.querySelector('#gather-sections [data-section="blue-ai"]').hidden = pattern !== "blue_ai_gather";
  document.querySelector('#gather-sections [data-section="pinedupe"]').hidden = pattern !== "pine_dupe";
  updateSections(document.getElementById("gather-settings"));
  drawOpenGatherCard();
}

//show this gather-list entry's saved settings
async function loadGatherEntryInputs() {
  const entry = fieldNo;
  const data = normalizeGatherFieldData(await eel.loadGatherEntry(entry - 1)());
  //another entry was selected while this one loaded; its own load will fill the page
  if (entry !== fieldNo) return;
  setActiveGatherFieldData(data);
  loadInputs({ ...data, shape: showGatherPatternOptions(data.shape) });
  updateGatherPatternUI();
}

//save this gather-list entry's settings; if that fails, tell the user and show the saved ones again
//the form still shows the previous entry while a newly selected one loads, so edits in that gap are not saved
let gatherEntryLoading = false;
async function persistGatherField(fieldData) {
  if (gatherEntryLoading || fieldFormOutdated) return;
  const field = getInputValue("field");
  try {
    if (Object.values(fieldData).some(Number.isNaN)) throw "enter a number";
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
  fieldData.shape = gatherPatternToSave(fieldData.shape);
  fieldData = rememberGatherPatternPreset(fieldData, fieldData.shape);
  setActiveGatherFieldData(fieldData);
  updateGatherPatternUI();
  persistGatherField(fieldData);
}

function saveFieldPatternChange() {
  let fieldData = getGatherFieldDataFromInputs();
  const previousPattern = activeGatherFieldData.shape || fieldData.shape;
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
  } else if (AI_PATTERNS.includes(selectedPattern)) {
    fieldData = { ...fieldData, ...DEFAULT_AI_PATTERN_GATHER_SETTINGS, shape: selectedPattern };
  }

  fieldData = rememberGatherPatternPreset(fieldData, selectedPattern);
  setActiveGatherFieldData(fieldData);
  showGatherPatternOptions(selectedPattern);
  loadInputs(fieldData);
  updateGatherPatternUI();
  persistGatherField(fieldData);
}
async function updateFieldEnable(ele) {
  if (fieldFormOutdated) return;
  const fields_enabled = (await loadSettings()).fields_enabled;
  fields_enabled[fieldNo - 1] = ele.checked;
  await saveSettingValue("profile", "fields_enabled", fields_enabled);
  renderGatherTabs(await loadSettings());
}

//point this entry at the field selected in the dropdown; it gets back the settings it last had there, or starts from the field's defaults
async function loadAndSaveField(ele) {
  if (fieldFormOutdated) return;
  try {
    await eel.setGatherEntryField(fieldNo - 1, getDropdownValue(ele))();
  } catch (error) {
    await rejectSettingChange("field", String(error?.errorText || error));
    setDropdownValue(ele, (await loadSettings()).fields[fieldNo - 1]);
  }
  await loadGatherEntryInputs();
}

const MIN_GATHER_FIELD_COUNT = 3;

//settings of fields whose gather-list entry has none of its own yet
let gatherFieldDefaults = {};

//what the field cards here and the rows on Home need; the cards still draw if it can't be read
async function loadGatherCardData() {
  try {
    gatherFieldDefaults = await eel.loadFields()();
    if (!gatherPatterns.length) gatherPatterns = await eel.getPatterns()();
  } catch (error) {
    console.error("Could not load the gather details:", error);
  }
}

function gatherEntryData(settings, index) {
  return { ...gatherFieldDefaults[settings.fields[index]], ...settings.fields_settings?.[index] };
}

//second line of a field card: the entry's number and pattern, then how long it gathers
function gatherCardDetails(number, enabled, data) {
  if (!enabled) return [`${number}. Off`, ""];
  const shape = String(data.shape || "");
  const pattern = gatherPatterns.find((x) => x.value.toLowerCase() === shape.toLowerCase());
  let time = "";
  if (data.infinite_gather) time = ", no limit";
  else if (data.mins) time = `, ${data.mins} ${Number(data.mins) === 1 ? "min" : "mins"}`;
  return [`${number}. ${pattern?.label || pattern?.name || shape}`, time];
}

function drawGatherCard(number, field, enabled, data) {
  const card = document.getElementById(`field-${number}`);
  if (!card) return;
  const name = toTitleCase(String(field || ""));
  const [details, time] = gatherCardDetails(number, enabled, data);
  const html = `${itemIcon(TASK_ICONS, `gather_${String(field).replaceAll(" ", "_")}`, name)}<span class="split-card-text split-wide"><span>${escapeHtml(name)}</span><small><span>${escapeHtml(details)}</span>${escapeHtml(time)}</small></span>`;
  if (card.drawn !== html) card.innerHTML = html;
  card.drawn = html;
  card.field = field;
  card.title = `${name} (${details}${time}). Drag or use Alt + ↑/↓ to reorder`;
  card.setAttribute("aria-label", card.title);
  card.classList.toggle("off", !enabled);
}

//one card per configured field; a field can only be removed while there are more than the minimum
function renderGatherTabs(settings) {
  const list = document.getElementById("gather-field-list");
  if (!list) return;
  const count = Math.max(settings.fields.length, MIN_GATHER_FIELD_COUNT);
  while (list.children.length > count) list.lastElementChild.remove();
  for (let i = 1; i <= count; i++) {
    if (i > list.children.length) {
      const card = document.createElement("div");
      card.setAttribute("role", "button");
      card.tabIndex = 0;
      card.id = `field-${i}`;
      card.className = "gather-tab-item split-card";
      card.draggable = true;
      list.appendChild(card);
    }
    const field = settings.fields[i - 1];
    drawGatherCard(i, field, settings.fields_enabled[i - 1], gatherEntryData(settings, i - 1));
  }
  const removeButton = document.getElementById("remove-field-button");
  removeButton.disabled = count <= MIN_GATHER_FIELD_COUNT;
  removeButton.title = removeButton.disabled
    ? `Keep at least ${MIN_GATHER_FIELD_COUNT} fields`
    : "Remove this field";
}

//redraw the open field's card from the settings on the page
function drawOpenGatherCard() {
  drawGatherCard(fieldNo, getSelectedGatherField(), document.getElementById("field_enable").checked, activeGatherFieldData);
}

//remove the entry, or move it to another place in the list
async function changeGatherOrder(from, to) {
  const moving = to !== undefined;
  const count = document.getElementsByClassName("gather-tab-item").length;
  if (moving ? to < 0 || to >= count || from === to : count <= MIN_GATHER_FIELD_COUNT) return;
  //the wait below can outlast a profile switch, so what the user saw is what has to match
  const profile = gatherProfile;
  const field = moving ? document.getElementById(`field-${from + 1}`).field : getSelectedGatherField();
  //a new task order from Home names entries by their place in this list, so it is saved first
  await taskListEditQueue;
  const { fields } = await loadSettings();
  try {
    if (moving) await eel.moveGatherEntry(from, field, to, profile)();
    else await eel.removeGatherEntry(from, field, profile)();
  } catch (error) {
    await rejectSettingChange("fields", String(error?.errorText || error));
    await switchGatherTab(document.getElementById(`field-${fieldNo}`));
    return;
  }
  //keep the same entry open
  const order = fields.map((_, i) => i);
  order.splice(from, 1);
  if (moving) order.splice(to, 0, from);
  const open = order.indexOf(Number(fieldNo) - 1);
  await switchGatherTab(document.getElementById(`field-${(open < 0 ? Math.min(from, order.length - 1) : open) + 1}`));
  if (moving) document.getElementById(`field-${to + 1}`).focus({ preventScroll: true });
  //the form shows the new places now, so edits can be saved while Home redraws
  fieldFormOutdated = false;
  await loadTasks();
}

async function addGatherField() {
  let count;
  try {
    count = await eel.addGatherEntry()();
  } catch (error) {
    await rejectSettingChange("fields", String(error?.errorText || error));
    return;
  }
  renderGatherTabs(await loadSettings());
  await switchGatherTab(document.getElementById(`field-${count}`));
}

//the profile the cards were drawn from
let gatherProfile = "";
async function switchGatherTab(target) {
  const profile = await eel.getCurrentProfile()();
  const settings = await loadSettings();
  gatherFieldDefaults = await eel.loadFields()();
  gatherProfile = profile;
  renderGatherTabs(settings);
  if (!target.isConnected) target = document.getElementById("field-1");
  localStorage.setItem("activeGatherSubtab", target.id);
  fieldNo = target.id.split("-")[1];
  gatherEntryLoading = true;
  try {
    Array.from(document.getElementsByClassName("gather-tab-item")).forEach((x) =>
      x.classList.remove("active")
    );
    target.classList.add("active");
    target.scrollIntoView({ block: "nearest" });
    document.getElementById("gather-title").textContent = `Gather Field ${fieldNo}`;
    document.getElementById("remove-field-button").setAttribute("aria-label", `Remove field ${fieldNo}`);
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

//a click on add or remove while the previous one is still saving is ignored, because the tabs on screen are out of date until it finishes.
//edits to a field are ignored too, since its place in the list may be changing, and the page then shows the saved settings again
let fieldOperationRunning = false;
let fieldFormOutdated = false;
async function runFieldOperation(operation) {
  if (fieldOperationRunning) return;
  fieldOperationRunning = fieldFormOutdated = true;
  try {
    await trackSave(operation());
  } finally {
    fieldOperationRunning = fieldFormOutdated = false;
  }
}

$("#gather-placeholder")
  .load("../htmlImports/tabs/gather.html", async () => {
    watchSections(document.getElementById("gather-settings"));
    await loadGatherPatterns();
    renderGatherTabs(await loadSettings());
    await switchGatherTab(
      document.getElementById(getActiveSubtab("activeGatherSubtab", "field-1"))
    );
  }) //load gather tab, restore active field once its done loading
  .on("click", "#add-field-button", () => runFieldOperation(addGatherField))
  .on("click", "#remove-field-button", () => {
    const number = Number(fieldNo);
    if (!confirm(`Remove Field ${number} (${toTitleCase(getSelectedGatherField())}) and its settings? This can't be undone.`)) return;
    runFieldOperation(() => changeGatherOrder(number - 1));
  })
  .on("keydown", ".gather-tab-item", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.currentTarget.click();
      return;
    }
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!event.altKey || !step) return;
    event.preventDefault();
    const from = Number(event.currentTarget.id.slice(6)) - 1;
    runFieldOperation(() => changeGatherOrder(from, from + step));
  })
  .on("dragstart", ".gather-tab-item", (event) => {
    if (fieldOperationRunning) return false;
    const card = event.currentTarget;
    event.originalEvent.dataTransfer.effectAllowed = "move";
    event.originalEvent.dataTransfer.setData("text/plain", card.id);
    card.classList.add("dragging");
  })
  .on("dragover", "#gather-field-list", (event) => {
    const list = event.currentTarget;
    const card = list.querySelector(".dragging");
    if (!card) return;
    event.preventDefault();
    const after = getDragAfterRowElement(list, event.originalEvent.clientY, ".gather-tab-item:not(.dragging)");
    list.insertBefore(card, after);
  })
  .on("dragend", ".gather-tab-item", (event) => {
    const card = event.currentTarget;
    const list = card.parentElement;
    const from = Number(card.id.slice(6)) - 1;
    const to = Array.from(list.children).indexOf(card);
    card.classList.remove("dragging");
    // Restore numbered DOM slots before repainting their new contents.
    list.insertBefore(card, document.getElementById(`field-${from + 2}`));
    if (event.originalEvent.dataTransfer.dropEffect !== "none") {
      runFieldOperation(() => changeGatherOrder(from, to));
    }
  })
  .on("drop", "#gather-field-list", (event) => event.preventDefault())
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
        await loadQuests();
        await loadBoost();
      } catch (err) {
        console.error(err);
        alert('Failed to import patterns.');
      }
    };
    input.click();
  })
  .on("click", "#reset-field-button", async (event) => {
    event.preventDefault();

    const currentFieldName = getSelectedGatherField();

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
      const fieldData = getGatherFieldDataFromInputs();
      fieldData.shape = gatherPatternToSave(fieldData.shape);
      await eel.saveField(currentFieldName, rememberGatherPatternPreset(fieldData, fieldData.shape))();
      alert(`Saved as the defaults for ${currentFieldName}.`);
    } catch (error) {
      alert(`The defaults for ${currentFieldName} were not saved: ${error?.errorText || error}`);
    }
  })
  .on("click", "#export-field-button", async (event) => {
    event.preventDefault();

    const currentFieldName = getSelectedGatherField();

    if (!currentFieldName) {
      alert("Please select a field first.");
      return;
    }

    try {
      const jsonSettings = await eel.exportFieldSettings(currentFieldName, fieldNo - 1)();

      if (jsonSettings) {
        const metadata = JSON.parse(jsonSettings).metadata || {};

        if (!(await copyText(jsonSettings))) throw new Error("The clipboard is not available");
        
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

    const currentFieldName = getSelectedGatherField();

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

    const currentFieldName = getSelectedGatherField();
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
  .on("click", "#loot-only-fuzzy-ai-tokens-button", (event) => {
    event.preventDefault();
    showFuzzyAITokenColor(document.getElementById("fuzzy-ai-token-list").dataset.hive, true);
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

    const afterElement = getDragAfterRowElement(
      event.currentTarget,
      event.originalEvent.clientY,
      ".fuzzy-ai-token-row:not(.dragging):not([hidden])"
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
