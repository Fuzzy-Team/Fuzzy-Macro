// Red AI's section on the Gather page. Its settings belong to the field, not to one entry of the gather list.
(() => {
const act = (name, ...args) => eel.featureAction("red_ai", name, ...args)();
const KEYS = { red_ai_enabled: "enabled", red_ai_width: "width" }; // the other inputs are named after their setting
let shown = {};
let request = 0;
let saves = Promise.resolve();

function show(state) {
  shown = state;
  const section = document.getElementById("red-ai-section");
  section.style.display = state.supported ? "block" : "none";
  document.querySelector('#gather-sections [data-section="red-ai"]').hidden = !state.supported;
  if (state.supported) {
    loadInputs(Object.fromEntries(Array.from(section.querySelectorAll("[id^='red_ai_']"), (input) => input.id)
      .filter((id) => (KEYS[id] || id) in state.settings).map((id) => [id, state.settings[KEYS[id] || id]])));
  }
  updateSections(document.getElementById("gather-settings"));
}

async function refresh() {
  const current = ++request;
  await saves;
  try {
    const state = await act("load", getSelectedGatherField());
    if (current === request) show(state); // another field may have been opened since
  } catch (error) {
    console.error("Failed to load the Red AI settings:", error);
  }
}

function save(input) {
  const { field, profile } = shown;
  const value = getInputValueFromElement(input);
  saves = saves.then(() => act("save", field, KEYS[input.id] || input.id, value, profile))
    .catch((error) => alert(`Red AI settings were not saved: ${error?.errorText || error}`));
  return refresh();
}

window.fuzzyFeatures = window.fuzzyFeatures || {};
window.fuzzyFeatures.red_ai = () => {
  const settings = document.getElementById("gather-settings");
  if (!settings || document.getElementById("red-ai-section")) return;
  const section = document.createElement("div");
  section.id = "red-ai-section";
  section.style.display = "none";
  document.getElementById("fuzzy-ai-gather-section").before(section);
  document.querySelector('#gather-sections [data-section="ai-gathering"]')
    .insertAdjacentHTML("beforebegin", '<button data-section="red-ai" hidden>Red AI</button>');

  const trigger = "window.fuzzyFeatures.red_ai.save(this)";
  buildStandardContainer(section, "Red AI", "Plays Precise Bee's targets for a red hive.", [
    withSubSettings(settingSwitch("red_ai_enabled", "Use Red AI in this Field", "Runs instead of the pattern above every time the macro gathers here. It sets its own camera, size and start location. Quests keep their own pattern", trigger), true, [
      settingDropdown("red_ai_width", "Width", "How far from the sprinkler it may walk", [1, 2, 3, 4, 5, 6, 7, 8], trigger),
      settingTextbox("red_ai_precision_stacks", "Precision Stacks to Keep", "Go for all 3 targets until you have this many stacks of Precision, from 1 to 10", "int", 2, trigger),
      settingTextbox("red_ai_precision_seconds", "Refresh Precision At (Seconds Left)", "Go for all 3 targets again when Precision has this many seconds left, up to 55", "int", 2, trigger),
      settingSwitch("red_ai_purple_only", "Only Purple Targets Without Scorching Star", "While Precision is fine and there is no Scorching Star, only go for the purple target. It drops a Precise Mark, and the other 2 turn into Red Boosts. When off, always go for all 3", trigger),
      settingSwitch("red_ai_stand_on_targets", "Stand on Hit Targets", "After each Target Practice, stand on a target you already hit until the bee shoots it. This collects every ability token, but uses up your Flame Heat to convert pollen. When off, this only happens when the backpack is almost full. Never happens during Scorching Star", trigger),
      settingSwitch("red_ai_star_refresh", "Refresh Precision When Scorching Star Starts", "Go for all 3 targets once when Scorching Star starts, unless you just did", trigger),
      settingDropdown("red_ai_star_purple", "Purple Targets at the Start of Scorching Star", "Then go for only the purple target this many times, anywhere on the field", ["0", "1", "2", "3"], trigger),
      settingDropdown("red_ai_star_marks", "Precise Marks to Keep Up During Scorching Star", "Go for only the purple target while fewer Precise Marks than this are close by", ["0", "1", "2", "3"], trigger),
    ]),
  ]);
  document.addEventListener("gatherfieldshown", refresh);
  refresh();
};
window.fuzzyFeatures.red_ai.save = save;
})();
