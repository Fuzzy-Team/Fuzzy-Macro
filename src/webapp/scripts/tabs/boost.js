//items that can be picked for a hotbar slot, in the order the game lists them. every/unit is the item's cooldown
//or buff time and becomes the slot's Use Every timer when picked. Sprinkler Builder has none: it is used once when
//gathering starts, not on an interval.
const boostHotbarItems = [
    { name: "Sprinkler Builder", icon: "./assets/icons/sprinkler_builder.png" },
    { name: "Black Balloon", icon: "./assets/icons/black_balloon.png", every: 5, unit: "mins" },
    { name: "Blue Extract", icon: "./assets/icons/blue_extract.png", every: 10, unit: "mins" },
    { name: "Box-O-Frogs", icon: "./assets/icons/box_o_frogs.png", every: 3, unit: "mins" },
    { name: "Coconut", icon: "/memory-match-icons/extreme/coconuts.webp", every: 10, unit: "secs" },
    { name: "Enzymes", icon: "./assets/icons/enzymes.png", every: 10, unit: "mins" },
    { name: "Field Dice", icon: "./assets/icons/field_dice.png", every: 15, unit: "mins" },
    { name: "Glitter", icon: "./assets/icons/glitter.png", every: 905, unit: "secs" },
    { name: "Glue", icon: "./assets/icons/glue.png", every: 10, unit: "mins" },
    { name: "Gumdrops", icon: "./assets/icons/gumdrops.png", every: 2, unit: "secs" },
    { name: "Jelly Beans", icon: "/memory-match-icons/normal/jelly%20beans.webp", every: 30, unit: "secs" },
    { name: "Micro-Converter", icon: "/memory-match-icons/normal/micro-converter.webp", every: 5, unit: "secs" },
    { name: "Oil", icon: "./assets/icons/oil.png", every: 10, unit: "mins" },
    { name: "Pink Balloon", icon: "./assets/icons/pink_balloon.png", every: 3, unit: "mins" },
    { name: "Purple Potion", icon: "./assets/icons/purple_potion.png", every: 15, unit: "mins" },
    { name: "Red Balloon", icon: "./assets/icons/red_balloon.png", every: 3, unit: "mins" },
    { name: "Red Extract", icon: "./assets/icons/red_extract.png", every: 10, unit: "mins" },
    { name: "Snowflake", icon: "./assets/icons/snowflake.png", every: 3, unit: "secs" },
    { name: "Stinger", icon: "/memory-match-icons/extreme/stingers.webp", every: 30, unit: "secs" },
    { name: "Super Smoothie", icon: "./assets/icons/super_smoothie.png", every: 20, unit: "mins" },
    { name: "Tropical Drink", icon: "./assets/icons/tropical_drink.png", every: 10, unit: "mins" },
    { name: "Whirligig", icon: "./assets/icons/whirligig.png", every: 3, unit: "mins" },
    { name: "White Balloon", icon: "./assets/icons/white_balloon.png", every: 5, unit: "mins" },
    { name: "Other", icon: "./assets/icons/other_item.svg" }, //any item that is not listed
].map((item) => ({ ...item, value: item.name.toLowerCase() }))

const boostHotbarItemOptions = [
    { label: "None", value: "none" },
    ...boostHotbarItems.map((item) => ({
        label: `<img src="${item.icon}" class="icon-img">${item.name}`,
        value: item.value,
    })),
]

//what a slot can have its own timer for, matching ACTIVITIES in modules/macro/hotbar.py
const hotbarActivities = [
    { label: "Gathering", value: "gathering" },
    { label: "Converting", value: "converting" },
    { label: "Travelling", value: "travelling" },
    { label: "Returning to Hive", value: "returning" },
    { label: "Full Bag", value: "full_bag" },
    { label: "Fighting Mondo", value: "mondo" },
]

//one setting holding {activity: {every, format}}; script.js reads and fills it through the two functions below
function buildActivityTimers(id) {
    const save = "saveSetting(this.closest('.activity-timers'), 'profile')"
    return `<div id="${id}" class="activity-timers">${hotbarActivities.map(({ label, value }) => `
        <div class="activity-timer" data-activity="${value}">
            <span>${label}</span>
            <input type="text" class="poppins-regular textbox" data-input-type="float" data-input-limit="0" aria-label="${label} interval" placeholder="Use Every" onkeypress="return textboxRestriction(this, event)" onchange="${save}">
            ${buildInput(`${id}_${value}_format`, { name: "dropdown", data: ["Secs", "Mins"], triggerFunction: save, length: 6 })}
        </div>`).join("")}
    </div>`
}

function readActivityTimers(ele) {
    const timers = {}
    ele.querySelectorAll(".activity-timer").forEach((row) => {
        const every = parseFloat(row.querySelector("input").value)
        if (every > 0) timers[row.dataset.activity] = { every, format: String(getDropdownValue(row.querySelector(".custom-select"))).toLowerCase() }
    })
    return timers
}

function showActivityTimers(ele, timers) {
    ele.querySelectorAll(".activity-timer").forEach((row) => {
        const timer = timers?.[row.dataset.activity]
        row.querySelector("input").value = timer?.every ?? ""
        setDropdownValue(row.querySelector(".custom-select"), timer?.format ?? "secs")
    })
}

//show the picked item's icon on the slot button and the slot panel
function updateBoostHotbarIcons() {
    for (let slot = 1; slot <= 7; slot++) {
        const dropdown = document.getElementById(`hotbar${slot}_item`)
        const frame = document.querySelector(`#boost-slot-${slot} .boost-hotbar-slot-frame`)
        const icon = document.querySelector(`#boost-hotbar-slot-${slot}-panel .boost-hotbar-panel-icon`)
        if (!dropdown || !frame || !icon) continue
        const itemValue = getDropdownValue(dropdown)
        const item = boostHotbarItems.find((x) => x.value === itemValue)
        const nextKey = item ? item.value : ""
        if (frame.dataset.itemValue !== nextKey) {
            const html = item ? `<img src="${item.icon}" alt="${item.name}">` : `<span class="boost-hotbar-slot-empty"></span>`
            frame.innerHTML = html
            icon.innerHTML = html
            frame.dataset.itemValue = nextKey
            icon.classList.toggle("boost-hotbar-panel-icon-empty", !item)
            const slotBtn = document.getElementById(`boost-slot-${slot}`)
            if (slotBtn) slotBtn.title = item ? `Slot ${slot}: ${item.name}` : `Slot ${slot}`
        }
        //the Field row only matters for In Field
        const fieldForm = document.getElementById(`hotbar${slot}_field`)?.closest("form")
        if (fieldForm) {
            const nextDisplay = getDropdownValue(document.getElementById(`hotbar${slot}_use_when`)) === "field" ? "" : "none"
            if (fieldForm.style.display !== nextDisplay) fieldForm.style.display = nextDisplay
        }
        //From Inventory needs an item that can be searched for by name
        const inventoryForm = document.getElementById(`hotbar${slot}_from_inventory`)?.closest("form")
        if (inventoryForm) {
            const nextDisplay = ["", "none", "other", "sprinkler builder"].includes(nextKey) ? "none" : ""
            if (inventoryForm.style.display !== nextDisplay) inventoryForm.style.display = nextDisplay
        }
    }
}

//save the picked item and set the slot's timer to the item's buff time. The timer can still be edited afterwards.
async function pickBoostHotbarItem(dropdown) {
    if (!(await saveSetting(dropdown, "profile"))) return
    updateBoostHotbarIcons()
    const slot = dropdown.id.match(/\d+/)[0]
    const item = boostHotbarItems.find((x) => x.value === getDropdownValue(dropdown))
    const nextKey = item ? item.value : ""
    const fromInventory = document.getElementById(`hotbar${slot}_from_inventory`)
    if (fromInventory && fromInventory.checked && ["", "none", "other", "sprinkler builder"].includes(nextKey)) {
        fromInventory.checked = false
        if (!(await saveSetting(fromInventory, "profile"))) return
    }
    if (!item || !item.every) return
    const valueEle = document.getElementById(`hotbar${slot}_use_every_value`)
    const formatEle = document.getElementById(`hotbar${slot}_use_every_format`)
    valueEle.value = item.every
    if (!(await saveSetting(valueEle, "profile"))) return
    setDropdownValue(formatEle, item.unit)
    await saveSetting(formatEle, "profile")
}

function switchBoostHotbarSlot(slot) {
    switchHotbarSlot("boost-hotbar", `boost-slot-${slot}`, `boost-hotbar-slot-${slot}-panel`)
}

let tadAltDefaultPatterns = [];

// List the patterns that work in a field. extra: options that aren't patterns.
function showTadAltPatterns(id, patterns, field, current, anyField, extra = []) {
    const { selected, options } = patternChoices(patterns, [field], current, anyField);
    setDropdownData(id, [...extra, ...options]);
    const dropdown = document.getElementById(id);
    if (dropdown) setDropdownValue(dropdown, selected);
}

function showTadAltDefaultPatterns(settings) {
    showTadAltPatterns("tad_alt_gather_shape", tadAltDefaultPatterns,
        settings.tad_alt_default_field || "pine tree", settings.tad_alt_gather_shape || "e_lol", settings.show_disabled_patterns);
}

async function saveTadAltDefaultField(input) {
    await saveSetting(input, "profile");
    showTadAltDefaultPatterns(await loadAllSettings());
}

async function loadBoost(){
    switchSubtab("boost", document.getElementById(getActiveSubtab("activeBoostSubtab", "boost-hotbar")))
    // Backend refreshes reload this tab while it is open; keep the slot the user selected.
    const activeSlot = document.querySelector("#boost-hotbar-strip .boost-hotbar-slot.active")
    switchBoostHotbarSlot(activeSlot ? Number(activeSlot.id.replace("boost-slot-", "")) : 1)
    //the sticker chips must exist before loadInputs ticks the saved ones
    await buildStickerKeepList();
    const settings = await loadAllSettings();
    loadInputs(settings);
    showKeptStickers();
    try {
        tadAltDefaultPatterns = await eel.getDefaultPatterns()();
        showTadAltDefaultPatterns(settings);
        const patterns = await eel.getPatterns()();
        for (const [id, field] of [
            ["tad_alt_pine_pattern", "pine tree"],
            ["tad_alt_bamboo_pattern", "bamboo"],
            ["tad_alt_blue_flower_pattern", "blue flower"],
        ]) {
            showTadAltPatterns(id, patterns, field, settings[id] || "default", settings.show_disabled_patterns,
                [{ label: "Alt's own", value: "default" }]);
        }
    } catch (error) {
        console.error("Could not load Alt Sync patterns", error);
    }
    const sendField = document.getElementById("tad_alt_send_field");
    if (sendField && getDropdownValue(sendField) === "none") setDropdownValue(sendField, "pine tree");
    refreshTadAltStatus();
    if (!tadAltStatusTimer) tadAltStatusTimer = setInterval(refreshTadAltStatus, 3000);
}

let tadAltStatusTimer = null;
let tadAltStatusInFlight = false;
// tab.js registers switchTab on this parent first. The sidebar items may not exist yet.
$("#tabs-placeholder").on("click", "#boost-tab", () => refreshTadAltStatus());
document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshTadAltStatus();
});
const tadAltSendStarted = {}; //alt number -> when its Send was pressed, in seconds

function isTadAltStatusVisible() {
    if (document.hidden) return false;
    const boostTab = document.getElementById("boost-tab");
    if (boostTab && !boostTab.classList.contains("active")) return false;
    const altTab = document.getElementById("boost-tad-alt-sync");
    if (altTab && !altTab.classList.contains("active")) return false;
    return true;
}

//Alts cannot answer over a webhook, so this shows what the host last sent: "sent" means Discord accepted the commands.
async function refreshTadAltStatus() {
    if (document.hidden || tadAltStatusInFlight || !document.getElementById("tad_alt_1_status")) return;
    if (!Object.keys(tadAltSendStarted).length && !isTadAltStatusVisible()) return;
    tadAltStatusInFlight = true;
    try {
        const status = await eel.getTadAltStatus()();
        for (const number of [1, 2, 3]) {
            const entry = status[number]?.at ? status[number] : null; //a hold written before the first send finishes has no time yet
            const ele = document.getElementById(`tad_alt_${number}_status`);
            if (!ele) continue;
            const sendStarted = tadAltSendStarted[number];
            if (sendStarted && (!entry || entry.at < sendStarted) && Date.now() / 1000 - sendStarted < 60) {
                ele.textContent = "Sending...";
                continue;
            }
            delete tadAltSendStarted[number];
            if (!entry) {
                ele.textContent = "Nothing sent yet";
                continue;
            }
            const field = String(entry.field).replace(/\b\w/g, (c) => c.toUpperCase());
            const time = new Date(entry.at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
            ele.textContent = entry.sent
                ? `Sent to ${field} at ${time}. Alt status unknown.`
                : `Could not send ${field} at ${time}.`;
        }
    } catch (error) {
        console.error("Could not read Alt Sync status", error);
    } finally {
        tadAltStatusInFlight = false;
    }
}

async function sendTadAlt(number, button) {
    if (button.classList.contains("active")) return;
    button.classList.add("active");
    const field = getDropdownValue(document.getElementById("tad_alt_send_field"));
    const statusEle = document.getElementById(`tad_alt_${number}_status`);
    try {
        const result = await eel.sendTadAltToField(number, field)();
        if (result.ok) {
            tadAltSendStarted[number] = Date.now() / 1000;
            statusEle.textContent = "Sending...";
        } else {
            statusEle.textContent = result.message;
        }
    } catch (error) {
        statusEle.textContent = "Could not send";
    } finally {
        button.classList.remove("active");
    }
}

async function copyHostFieldSettingsToTadAlt(button) {
    if (button.classList.contains("active")) return;
    button.classList.add("active");
    try {
        const settings = await loadAllSettings();
        const fieldName = String(settings.tad_alt_default_field || "pine tree").trim();
        const normalizedFieldName = fieldName.toLowerCase().replaceAll("_", " ").replace(/\s+/g, " ");
        const isField = (name) =>
            String(name).trim().toLowerCase().replaceAll("_", " ").replace(/\s+/g, " ") === normalizedFieldName;
        // The Gather tab saves its settings per entry; the field's own are only the defaults for new entries.
        const entries = settings.fields.map((name, index) => index).filter((index) => isField(settings.fields[index]));
        const entry = entries.find((index) => settings.fields_enabled[index]) ?? entries[0];
        const source = entry === undefined
            ? Object.entries(await eel.loadFields()()).find(([name]) => isField(name))?.[1]
            : await eel.loadGatherEntry(entry)();
        if (!source) throw new Error(`No host settings found for ${fieldName}`);

        const copied = {
            tad_alt_gather_shape: source.shape || "e_lol",
            tad_alt_gather_size: source.size || "m",
            tad_alt_gather_width: source.width ?? 5,
            tad_alt_gather_shift_lock: Boolean(source.shift_lock),
            tad_alt_gather_drift_compensation: Boolean(source.field_drift_compensation),
            tad_alt_gather_invert_lr: Boolean(source.invert_lr),
            tad_alt_gather_invert_fb: Boolean(source.invert_fb),
            tad_alt_gather_turn: source.turn || "none",
            tad_alt_gather_turn_times: source.turn_times ?? 1,
            tad_alt_gather_start_location: source.start_location || "center",
            tad_alt_gather_distance: source.distance ?? 1,
            tad_alt_gather_goo: Boolean(source.goo),
            tad_alt_gather_goo_interval: source.goo_interval ?? 3,
        };

        await eel.saveDictProfileSettings(copied)();
        loadInputs(copied);
        showTadAltDefaultPatterns({ ...settings, ...copied });
        button.textContent = "Copied";
    } catch (error) {
        console.error("Could not copy host field settings to Alt Sync", error);
        button.textContent = "Copy Failed";
    } finally {
        setTimeout(() => {
            button.classList.remove("active");
            button.textContent = "Copy Settings";
        }, 900);
    }
}


function clearAFBData(ele){
    flashButton(ele, () => eel.clearAFB())
}

$("#boost-placeholder")
.load("../htmlImports/tabs/boost.html", loadBoost) //load boost tab
.on("click", ".boost-tab-item", (event) => {
    switchSubtab("boost", event.currentTarget)
    if (event.currentTarget.id === "boost-tad-alt-sync") refreshTadAltStatus()
}) //navigate between tabs
