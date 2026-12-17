
function switchBoostTab(target){
    switchSubtab("boost", target)
}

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

//buff conditions a hotbar slot can wait for, shared with the Hotbar Buff tool. Values match buffTriggers.py.
const buffTriggerBuffs = [
    ["scorching_star", "Scorching Star"],
    ["pop_star", "Pop Star"],
    ["gummy_star", "Gummy Star"],
    ["star_shower", "Star Shower"],
    ["x_flame", "X-Flame"],
    ["coconut_combo", "Coconut Combo"],
    ["gummy_baller", "Gummyballer"],
    ["gummy_morph", "Gummy Morph"],
]
const buffTriggerOptions = [
    { label: "None", value: "none" },
    ...buffTriggerBuffs.flatMap(([value, name]) => [
        { label: `While ${name} is active`, value: `on_${value}` },
        { label: `While ${name} isn't active`, value: `not_${value}` },
    ]),
    { label: "Re-Smoothie", value: "re_smoothie" },
    { label: "Re-Glitter", value: "re_glitter" },
]
const buffTriggerHelp = "Also wait for a buff. Stars count as active while they run after their passive fills. Re-Smoothie uses the slot when Super Smoothie runs out, Re-Glitter when the field below has no field boost. Buffs are only read on Windows at 100% scale or a non-Retina Mac screen for now."

//show the Field row for the settings that use it
function updateHotbarFieldRow(useWhenId, triggerId, fieldId) {
    const fieldForm = document.getElementById(fieldId)?.closest("form")
    if (!fieldForm) return
    const useWhen = useWhenId ? getDropdownValue(document.getElementById(useWhenId)) : ""
    const trigger = getDropdownValue(document.getElementById(triggerId))
    fieldForm.style.display = useWhen === "field" || trigger === "re_glitter" ? "" : "none"
}

//show the picked item's icon on the slot button and the slot panel
function updateBoostHotbarIcons() {
    for (let slot = 1; slot <= 7; slot++) {
        const dropdown = document.getElementById(`hotbar${slot}_item`)
        const frame = document.querySelector(`#boost-slot-${slot} .boost-hotbar-slot-frame`)
        const icon = document.querySelector(`#boost-hotbar-slot-${slot}-panel .boost-hotbar-panel-icon`)
        if (!dropdown || !frame || !icon) continue
        const item = boostHotbarItems.find((x) => x.value === getDropdownValue(dropdown))
        const html = item ? `<img src="${item.icon}" alt="${item.name}">` : `<span class="boost-hotbar-slot-empty"></span>`
        frame.innerHTML = html
        icon.innerHTML = html
        icon.classList.toggle("boost-hotbar-panel-icon-empty", !item)
        document.getElementById(`boost-slot-${slot}`).title = item ? `Slot ${slot}: ${item.name}` : `Slot ${slot}`
        //the Field row only matters for In Field and Re-Glitter
        updateHotbarFieldRow(`hotbar${slot}_use_when`, `hotbar${slot}_buff_trigger`, `hotbar${slot}_field`)
    }
}

//save the picked item and set the slot's timer to the item's buff time. The timer can still be edited afterwards.
async function pickBoostHotbarItem(dropdown) {
    if (!(await saveSetting(dropdown, "profile"))) return
    const slot = dropdown.id.match(/\d+/)[0]
    const item = boostHotbarItems.find((x) => x.value === getDropdownValue(dropdown))
    if (!item || !item.every) return
    const valueEle = document.getElementById(`hotbar${slot}_use_every_value`)
    const formatEle = document.getElementById(`hotbar${slot}_use_every_format`)
    valueEle.value = item.every
    if (!(await saveSetting(valueEle, "profile"))) return
    setDropdownValue(formatEle, item.unit)
    await saveSetting(formatEle, "profile")
}

function switchBoostHotbarSlot(slot) {
    Array.from(document.getElementsByClassName("boost-hotbar-slot")).forEach((button) => {
        button.classList.remove("active")
    })
    Array.from(document.getElementsByClassName("boost-hotbar-panel")).forEach((panel) => {
        panel.classList.remove("active")
    })

    const button = document.getElementById(`boost-slot-${slot}`)
    const panel = document.getElementById(`boost-hotbar-slot-${slot}-panel`)
    if (!button || !panel) return

    button.classList.add("active")
    panel.classList.add("active")
}

async function loadBoost(){
    switchBoostTab(document.getElementById(getActiveSubtab("activeBoostSubtab", "boost-hotbar")))
    // Backend refreshes reload this tab while it is open; keep the slot the user selected.
    const activeSlot = document.querySelector("#boost-hotbar-strip .boost-hotbar-slot.active")
    switchBoostHotbarSlot(activeSlot ? Number(activeSlot.id.replace("boost-slot-", "")) : 1)
    const settings = await loadAllSettings();
    loadInputs(settings);
    try {
        const patterns = await eel.getDefaultPatterns()();
        setDropdownData("tad_alt_gather_shape", patterns);
        const patternDropdown = document.getElementById("tad_alt_gather_shape");
        if (patternDropdown) setDropdownValue(patternDropdown, settings.tad_alt_gather_shape || "e_lol");
        const boostPatterns = [{ label: "Alt's own", value: "default" }, ...(await eel.getPatterns()())];
        for (const id of ["tad_alt_pine_pattern", "tad_alt_bamboo_pattern", "tad_alt_blue_flower_pattern"]) {
            setDropdownData(id, boostPatterns);
            const dropdown = document.getElementById(id);
            if (dropdown) setDropdownValue(dropdown, settings[id] || "default");
        }
    } catch (error) {
        console.error("Could not load Alt Sync patterns", error);
    }
    const sendField = document.getElementById("tad_alt_send_field");
    if (sendField && getDropdownValue(sendField) === "none") setDropdownValue(sendField, "pine tree");
    refreshTadAltStatus();
    clearInterval(tadAltStatusTimer);
    tadAltStatusTimer = setInterval(refreshTadAltStatus, 3000);
}

let tadAltStatusTimer = null;
const tadAltSendStarted = {}; //alt number -> when its Send was pressed, in seconds

//Alts cannot answer over a webhook, so this shows what the host last sent: "sent" means Discord accepted the commands.
async function refreshTadAltStatus() {
    if (!document.getElementById("tad_alt_1_status")) {
        clearInterval(tadAltStatusTimer);
        return;
    }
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
        const allFields = await eel.loadFields()();
        const sourceEntry = Object.entries(allFields).find(([key]) =>
            String(key).trim().toLowerCase().replaceAll("_", " ").replace(/\s+/g, " ") === normalizedFieldName
        );
        const source = sourceEntry?.[1];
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
.load("../htmlImports/tabs/boost.html", loadBoost) //load kill tab
.on("click", ".boost-tab-item", (event) => switchBoostTab(event.currentTarget)) //navigate between tabs
