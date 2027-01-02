let questObjectiveTypes = [];
let questPatterns = [];
let questObjectiveSettingsRequest = 0;
// Objective Type dropdown options. The catalog has too many objectives for one list.
const questObjectiveGroups = [
    {label: "Pollen by Color", value: "pollen", kinds: ["pollen"]},
    {label: "Pollen in a Field", value: "gather", kinds: ["gather"]},
    {label: "Tokens", value: "token", kinds: ["token", "fieldtoken"]},
    {label: "Goo", value: "goo", kinds: ["pollengoo", "gathergoo"]},
    {label: "Bloom Petals", value: "petal", kinds: ["gatherpetal"]},
    {label: "Use Items", value: "use", kinds: ["use"]},
];

function questObjectiveGroup(key) {
    return questObjectiveGroups.find(group => group.kinds.includes(key.split("_")[0]));
}

// [setting name, name, bees the giver needs in your hive, only there during Beesmas]
const questGivers = [
    ["polar_bear", "Polar Bear"],
    ["brown_bear", "Brown Bear"],
    ["black_bear", "Black Bear"],
    ["honey_bee", "Honey Bee"],
    ["bucko_bee", "Bucko Bee"],
    ["riley_bee", "Riley Bee"],
    ["panda_bear", "Panda Bear", 5],
    ["science_bear", "Science Bear", 10],
    ["mother_bear", "Mother Bear"],
    ["onett", "Onett", 30],
    ["spirit_bear", "Spirit Bear", 35],
    ["bee_bear", "Bee Bear", 0, true],
];

// Each giver's tile holds both of its settings. Settings search reads the hidden text.
function buildQuestGivers(parent) {
    buildStandardContainer(parent, "", "Turn on the quest givers to do quests for. Panda Bear, Science Bear, Mother Bear, Onett and Spirit Bear also ask for things the macro can't do, and those are left for you.", [
        withSubSettings(settingSwitch("quest_beesmas", "Do Beesmas Quests", "During Beesmas, also do the Beesmas quests of the quest givers you turn on"), true, [
            settingSwitch("quest_only_beesmas", "Only Beesmas Quests", "Leave their normal quests alone during Beesmas. Polar Bear's normal quests are still done"),
            { id: "open-beesmas-tasks-button", title: "Beesmas Tasks", desc: "Turn off the tasks of a Beesmas quest that you want to do yourself",
              type: { name: "button", text: "Choose Tasks", triggerFunction: "openBeesmasTasks()" } },
        ]),
    ]);
    parent.lastElementChild.insertAdjacentHTML("beforeend", `<div class="quest-givers">${questGivers.map(([key, name, bees, seasonal]) => {
        const desc = `Complete ${name}'s quests.${bees ? ` Needs ${bees} bees in your hive (Bees in Config).` : ""}${seasonal ? " Do Beesmas Quests must be on. Some tasks are left for you." : ""}`;
        const interruptDesc = `Interrupt gathering for mobs required by ${name}'s active quest`;
        return `
        <div class="quest-giver${seasonal ? " beesmas-only" : ""}">
            <form title="${desc}" onsubmit="return false">
                ${itemIcon(TASK_ICONS, `quest_${key}`, name)}
                <div class="task-text">
                    <label for="${key}_quest">${name}</label>
                    <p hidden>${desc}</p>
                    ${bees ? `<small>Needs ${bees} bees</small>` : ""}
                </div>
                ${switchHTML(`${key}_quest`, name)}
            </form>
            <form title="${interruptDesc}" onsubmit="return false">
                <div class="task-text">
                    <label for="${key}_quest_gather_interrupt"><span hidden>${name}: </span>Interrupt gathering for mobs</label>
                    <p hidden>${interruptDesc}</p>
                </div>
                ${buildInput(`${key}_quest_gather_interrupt`, { name: "checkbox", triggerFunction: saveProfileTriggerFunction })}
            </form>
        </div>`;
    }).join("")}</div>`);
}

let beesmasQuests = [];
let openBeesmasGiver = "";
let openBeesmasTitle = "";

// Bee Bear has several Beesmas quests, every other giver one
function openBeesmasQuest() {
    const hidden = document.body.classList.contains("beesmas-off") ? "Bee Bear" : "";
    const quests = beesmasQuests.filter(item => item.giver === openBeesmasGiver && item.giver !== hidden);
    return quests.find(item => item.title === openBeesmasTitle) || quests[0] || beesmasQuests[0];
}

function showBeesmasTasks() {
    const quest = openBeesmasQuest();
    openBeesmasGiver = quest.giver;
    openBeesmasTitle = quest.title;
    const line = beesmasQuests.filter(item => item.giver === openBeesmasGiver);
    const offLabel = tasks => {
        const off = tasks.filter(task => !task.manual && !task.on).length;
        return off ? ` <small>${off} off</small>` : "";
    };
    const lineButtons = document.getElementById("beesmas-task-line");
    lineButtons.hidden = line.length < 2;
    lineButtons.innerHTML = line.map(({title, tasks}) =>
        `<button type="button" data-beesmas-title="${escapeHtml(title)}" aria-pressed="${title === openBeesmasTitle}">${escapeHtml(title)}${offLabel(tasks)}</button>`).join("");
    document.getElementById("beesmas-task-quests").innerHTML = [...new Set(beesmasQuests.map(item => item.giver))].map(giver => {
        const tasks = beesmasQuests.filter(item => item.giver === giver).flatMap(item => item.tasks);
        return `<button type="button"${giver === "Bee Bear" ? ' class="beesmas-only"' : ""} data-beesmas-giver="${giver}" aria-pressed="${giver === openBeesmasGiver}">${giver}${offLabel(tasks)}</button>`;
    }).join("");
    const macroTasks = quest.tasks.filter(task => !task.manual);
    const manualTasks = quest.tasks.filter(task => task.manual);
    document.getElementById("beesmas-task-title").textContent = quest.title;
    document.getElementById("beesmas-task-bulk").hidden = !macroTasks.length;
    document.getElementById("beesmas-task-list").innerHTML = macroTasks.map(task => `
        <label class="checkbox-container beesmas-task${task.need ? " waiting" : ""}">
            <input type="checkbox" data-beesmas-task="${escapeHtml(task.key)}"${task.on ? " checked" : ""}>
            <span class="checkmark"></span>
            <span>${escapeHtml(task.label)}${task.need ? `<small>${escapeHtml(task.need)}</small>` : ""}</span>
        </label>`).join("") || "<p>The macro can't do any task of this quest.</p>";
    document.getElementById("beesmas-task-manual").innerHTML = manualTasks.length
        ? `<h4>Always yours to do</h4><ul>${manualTasks.map(task => `<li>${escapeHtml(task.label)}</li>`).join("")}</ul>` : "";
}

async function openBeesmasTasks() {
    beesmasQuests = await eel.getBeesmasQuestTasks()();
    showBeesmasTasks();
    document.getElementById("beesmas-tasks-modal").style.display = "flex";
}

function closeBeesmasTasks() {
    document.getElementById("beesmas-tasks-modal").style.display = "none";
}

// turns the open quest's tasks on or off and saves the ones that are off, for every quest
async function setBeesmasTasks(keys, on) {
    const tasks = beesmasQuests.flatMap(quest => quest.tasks);
    tasks.filter(task => keys.includes(task.key)).forEach(task => { task.on = on; });
    showBeesmasTasks();
    const off = tasks.filter(task => !task.manual && !task.on).map(task => task.key);
    await trackSave(saveSettingValue("profile", "quest_beesmas_off_tasks", off));
}

function setOpenBeesmasQuest(on) {
    return setBeesmasTasks(openBeesmasQuest().tasks.filter(task => !task.manual).map(task => task.key), on);
}

const questObjectiveIcons = {
    pollen_honey: "honey",
    pollen_conversion: "token_link_token",
    fieldtoken_blueberry: "blueberry",
    fieldtoken_strawberry: "strawberry",
    token_blueability: "blue_bomb_sync_token",
    token_redability: "red_bomb_sync_token",
    token_blueboost: "blue_boost_token",
    token_redboost: "red_boost_token",
    token_bomb: "buzz_bomb_token",
    token_honey: "honeytoken",
    token_rage: "rage_token",
    use_blueextract: "../icons/blue_extract",
    use_redextract: "../icons/red_extract",
    use_cloudvial: "cloud_vial",
    use_fielddice: "field_dice",
    use_magicbean: "magic_bean",
};

let openQuestObjective = "pollen_red";

// True once any of an objective's settings is no longer left to Auto
function questObjectiveChanged(key, settings) {
    return ["field", "pattern", ...Array.from(questGatherInputs(), input => input.id.slice("quest_mapping_".length))].some(property => {
        const value = String(settings[`quest_objective_${key}_${property}`] ?? "").toLowerCase();
        return !["", "auto", "no override"].includes(value) && !(property === "mins" && Number(value) === 0);
    });
}

function showQuestObjectiveTiles(settings) {
    const group = questObjectiveGroup(openQuestObjective);
    document.querySelectorAll("#quest-objective-groups button").forEach(button =>
        button.setAttribute("aria-pressed", String(button.dataset.objectiveGroup === group.value)));
    document.getElementById("quest-objective-tiles").innerHTML = questObjectiveTypes.filter(item => questObjectiveGroup(item.value) === group).map(({value, label, field}) => {
        const [kind, color] = value.split("_");
        const changed = questObjectiveChanged(value, settings);
        const icon = field ? itemIcon(FIELD_ICONS, field.replaceAll(" ", "_"), field)
            : kind.startsWith("pollen") && !questObjectiveIcons[value] ? `<span class="item-icon quest-color ${color}" aria-hidden="true"></span>`
            : itemIcon(questObjectiveIcons, value, label);
        const name = label.replace(/^(Pollen in|Goo in|Bloom Petals in|Collect|Use) /, "").replace(/ Tokens$/, "");
        return `<button type="button" class="quest-objective${changed ? " changed" : ""}" data-objective="${value}" aria-pressed="${value === openQuestObjective}" title="${label}${changed ? " (changed)" : ""}">${icon}<span>${name}</span>${changed ? `<span class="quest-changed">Changed</span>` : ""}</button>`;
    }).join("");
    const count = questObjectiveTypes.filter(item => questObjectiveChanged(item.value, settings)).length;
    setQuestCard("objectives", count ? `${count} changed` : "All on Auto");
}

// what a card on the left says is set
function setQuestCard(id, state) {
    const card = document.getElementById(`quests-${id}`);
    card.querySelector("small").textContent = state;
    card.title = `${card.querySelector(".tab-name").textContent} (${state})`;
    card.setAttribute("aria-label", card.title);
}

function updateQuestCards() {
    const watch = document.getElementById("quest_progress_watch");
    if (!watch) return;
    const seconds = document.getElementById("quest_progress_check_seconds").value;
    const interval = getDropdownValue(document.getElementById("quest_progress_check_mode")) === "interval";
    setQuestCard("progress", !watch.checked ? "Off" : interval ? `Every ${seconds} sec${Number(seconds) === 1 ? "" : "s"}` : "Every pattern loop");
    setQuestCard("scheduling", document.querySelector("#quest_scheduling .value").textContent.trim());
    setQuestCard("petals", document.getElementById("ignore_petal_quests").checked ? "Ignored" : "On");
}

function setQuestMappingLoading(loading) {
    for (const id of ["quest_mapping_field", "quest_mapping_pattern", "open-quest-gather-button"]) {
        document.getElementById(id).style.pointerEvents = loading ? "none" : "";
    }
}

function updateQuestAutoLabels(defaults) {
    for (const [property, value] of Object.entries(defaults)) {
        const input = document.getElementById(`quest_mapping_${property}`);
        if (property === "mins") {
            input.closest("form").querySelector("p").textContent = `0 = Auto - ${value} mins`;
            continue;
        }
        const auto = input.querySelector('.option[data-value="auto"], .option[data-value="no override"]');
        const normalized = typeof value === "boolean" ? (value ? "on" : "off") : String(value).toLowerCase();
        const option = Array.from(input.querySelectorAll(".option")).find(item => item.dataset.value === normalized);
        let label = option?.textContent || toTitleCase(String(value));
        if (property === "pattern") label = questPatterns.find(pattern => pattern.value === value)?.label || String(value);
        if (property === "backpack") label = `${value}%`;
        auto.textContent = `Auto - ${label}`;
    }
}

async function saveQuestMappingSetting(input) {
    const request = ++questObjectiveSettingsRequest;
    setQuestMappingLoading(true);
    const key = openQuestObjective;
    await saveSetting(input, "profile");
    if (request === questObjectiveSettingsRequest && openQuestObjective === key) await showQuestObjectiveSettings(key);
}

// List the patterns that work in the objective's field, or in any field Auto may pick.
function showQuestPatterns(objective, settings) {
    const prefix = `quest_objective_${objective.value}_`;
    const field = settings[prefix + "field"];
    const {selected, options} = patternChoices(questPatterns,
        objective.fields.includes(field) ? [field] : objective.fields, settings[prefix + "pattern"],
        settings.show_disabled_patterns);
    const hiddenPatterns = settings.hidden_patterns || [];
    setDropdownData("quest_mapping_pattern", [{label: "Auto", value: "auto"}, ...options.filter(pattern =>
        !hiddenPatterns.includes(pattern.value.toLowerCase()) || pattern.value.toLowerCase() === String(selected || "").toLowerCase())]);
}

async function showQuestObjectiveSettings(key, settings) {
    const objective = questObjectiveTypes.find(item => item.value === key);
    if (!objective) return;
    openQuestObjective = key;
    const request = ++questObjectiveSettingsRequest;
    setQuestMappingLoading(true);
    const prefix = `quest_objective_${key}_`;
    for (const input of [document.getElementById("quest_mapping_field"), document.getElementById("quest_mapping_pattern"), ...questGatherInputs()]) {
        input.dataset.settingId = prefix + input.id.slice("quest_mapping_".length);
    }
    settings = settings || await loadAllSettings();
    if (request !== questObjectiveSettingsRequest) return;
    showQuestObjectiveTiles(settings);
    const defaults = await eel.getQuestGatherDefaults(key, settings)();
    if (request !== questObjectiveSettingsRequest || openQuestObjective !== key) return;
    showQuestPatterns(objective, settings);
    const fieldOptions = objective.fields.map(field => ({
        label: fieldLabel(field),
        value: field,
    }));
    setDropdownData("quest_mapping_field", [{label: "Auto", value: "auto"}, ...fieldOptions]);
    document.getElementById("quest_mapping_field").closest("form").style.display = objective.field ? "none" : "flex";
    const useAntChallenge = key === "token_rage" && settings[prefix + "field"] === "auto";
    document.getElementById("quest_mapping_field").closest("form").querySelector("p").textContent = key === "token_rage"
        ? "Auto uses Ant Challenge; choose a field to gather instead" : "Auto may change with active quests";
    for (const id of ["quest_mapping_pattern", "open-quest-gather-button"]) {
        document.getElementById(id).closest("form").style.display = useAntChallenge ? "none" : "flex";
    }
    updateQuestAutoLabels(defaults);
    loadInputs(settings);
    setQuestMappingLoading(false);
    const heading = document.getElementById("objective-gather-settings");
    heading.textContent = objective.label;
    heading.parentElement.style.display = "block";
}

function questGatherInputs() {
    // a dropdown's menu and options have ids that start the same way
    return document.querySelectorAll('#quest-gather-modal .custom-select[id^="quest_mapping_"], #quest-gather-modal input[id^="quest_mapping_"]');
}

async function openQuestGatherSettings() {
    const request = ++questObjectiveSettingsRequest;
    setQuestMappingLoading(true);
    const key = openQuestObjective;
    document.getElementById("quest-gather-objective").textContent = questObjectiveTypes.find(item => item.value === key).label;
    const settings = await loadAllSettings();
    const defaults = await eel.getQuestGatherDefaults(key, settings)();
    if (request !== questObjectiveSettingsRequest || openQuestObjective !== key) return;
    updateQuestAutoLabels(defaults);
    loadInputs(settings);
    setQuestMappingLoading(false);
    document.getElementById("quest-gather-modal").style.display = "flex";
}

function closeQuestGatherSettings() {
    document.getElementById("quest-gather-modal").style.display = "none";
}

async function saveQuestGatherSettings() {
    const changes = Object.fromEntries(Array.from(questGatherInputs(), input =>
        [input.dataset.settingId, getInputValueFromElement(input)]));
    try {
        await eel.saveDictProfileSettings(changes)();
    } catch (error) {
        alert(`Gather settings were not saved: ${error?.errorText || error}`);
        return;
    }
    closeQuestGatherSettings();
    showQuestObjectiveTiles(await loadAllSettings());
}

async function loadQuests(){
    const request = ++questObjectiveSettingsRequest;
    openSplitPage("quests", document.getElementById(getActiveSubtab("activeQuestsSubtab", "quests-givers")));
    document.getElementById("objective-gather-settings").parentElement.style.display = "none";
    const [patterns, objectives, settings] = await Promise.all([
        eel.getPatterns()(), eel.getQuestObjectiveTypes()(), loadAllSettings(),
    ]);
    if (request !== questObjectiveSettingsRequest) return;
    questObjectiveTypes = objectives;
    questPatterns = patterns;
    setDropdownData("cooldown_field", [{label: "None - Wait at Hive", value: "none"},
        ...Array.from(new Set(objectives.flatMap(objective => objective.fields))).sort().map(field => ({
            label: fieldLabel(field), value: field,
        }))]);
    const key = objectives.some(item => item.value === openQuestObjective) ? openQuestObjective : objectives[0]?.value;
    await showQuestObjectiveSettings(key, settings);
}

$("#quests-placeholder")
.load("../htmlImports/tabs/quests.html", loadQuests) //load quests tab
.on("click", ".quests-tab-item", (event) => openSplitPage("quests", event.currentTarget)) //navigate between pages
.on("click", "[data-objective-group]", ({ currentTarget }) => showQuestObjectiveSettings(
    questObjectiveTypes.find(item => questObjectiveGroup(item.value)?.value === currentTarget.dataset.objectiveGroup)?.value))
.on("click", "[data-objective]", async ({ currentTarget }) => {
    const key = currentTarget.dataset.objective;
    await showQuestObjectiveSettings(key);
    // the tiles were drawn again, so put the keyboard back where it was
    if (document.activeElement === document.body) document.querySelector(`[data-objective="${key}"]`)?.focus({ preventScroll: true });
})
.on("click", "[data-beesmas-giver]", ({ currentTarget }) => {
    openBeesmasGiver = currentTarget.dataset.beesmasGiver;
    showBeesmasTasks();
    document.querySelector(`[data-beesmas-giver="${openBeesmasGiver}"]`).focus({ preventScroll: true });
})
.on("click", "[data-beesmas-title]", ({ currentTarget }) => {
    openBeesmasTitle = currentTarget.dataset.beesmasTitle;
    showBeesmasTasks();
    document.querySelector("#beesmas-task-line [aria-pressed=true]").focus({ preventScroll: true });
})
.on("change", "[data-beesmas-task]", async ({ currentTarget }) => {
    const key = currentTarget.dataset.beesmasTask;
    await setBeesmasTasks([key], currentTarget.checked);
    Array.from(document.querySelectorAll("[data-beesmas-task]")).find(input => input.dataset.beesmasTask === key)?.focus({ preventScroll: true });
})
.on("change", "input", () => { refreshTaskCards(); updateQuestCards(); })
