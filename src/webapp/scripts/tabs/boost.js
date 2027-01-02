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
            ${buildInput(`${id}_${value}_format`, { name: "dropdown", data: ["Secs", "Mins"], triggerFunction: save, length: 6, label: `${label} unit` })}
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

//settings elsewhere that name the hotbar slot of an item. 0 means the item is found in the inventory
const sprinklerItem = "sprinkler builder"
const hotbarSlotLinks = [
    { item: sprinklerItem, settings: { sprinkler_slot: "general" } },
    { item: "gumdrops", settings: { goo_slot: "general" } },
    { item: "glitter", settings: { glitter_slot: "general", AFB_slotG: "profile", tad_alt_glitter_slot: "profile" }, inventory: true },
    { item: "field dice", settings: { AFB_slotD: "profile" }, inventory: true },
]

//Auto Field Boost's dice slot can also hold Smooth or Loaded Dice, which the hotbar has no item for
function isHotbarLinkActive(link, settings) {
    return link.item !== "field dice" || String(settings.AFB_dice).trim().toLowerCase() === link.item
}

//what else has to change to keep the hotbar and the slot settings together after changedId was saved, as
//[type, id, value]. This never starts a slot by itself, and only stops the slot an item has moved out of.
//filled is what fillHotbarItems showed in slots that have no item saved
function hotbarSlotChanges(settings, changedId, filled = {}) {
    const next = { ...settings }
    const changes = new Map()
    const set = (type, id, value) => {
        if (String(next[id]) === String(value)) return
        next[id] = value
        changes.set(id, [type, id, value])
    }
    const held = (slot) => (next[`hotbar${slot}_from_inventory`] ? "none" : String(next[`hotbar${slot}_item`] ?? "none"))
    const clearOthers = (item, slot) => slotArray.forEach((other) => {
        if (other === slot || (held(other) !== item && (held(other) !== "none" || filled[other] !== item))) return
        set("profile", `hotbar${other}_item`, "none")
        //its timer would press whatever is there now
        set("profile", `hotbar${other}_use_when`, "never")
    })
    //an old profile can have another item saved in the sprinkler's slot. Nothing may be pointed at it there
    const slotOf = (item) => slotArray.find((slot) =>
        held(slot) === item && (item === sprinklerItem || slot !== Number(next.sprinkler_slot)))
    const point = (link, slot) => Object.entries(link.settings).forEach(([id, type]) => set(type, id, slot))
    //settings of other items that still name this slot move to where their item is
    const release = (slot, item) => hotbarSlotLinks.forEach((link) => {
        //Smooth or Loaded Dice can only be the slot's item if it is empty or "Other"
        const active = isHotbarLinkActive(link, next)
        if (active ? link.item === item : ["none", "other"].includes(item)) return
        const slotNow = (active ? slotOf(link.item) : undefined) ?? (link.inventory ? 0 : undefined)
        if (slotNow === undefined) return
        for (const [id, type] of Object.entries(link.settings)) {
            if (String(next[id]) === String(slot)) set(type, id, slotNow)
        }
    })
    //a planter can't be in the sprinkler's slot, so it is found in the inventory instead
    const releasePlanters = (slot) => Object.keys(next).forEach((id) => {
        if (/^planter_hotbar_.+_slot$/.test(id) && String(next[id]) === String(slot)) set("profile", id, 0)
    })

    const slotChanged = changedId.match(/^hotbar(\d)_(item|from_inventory)$/)
    if (slotChanged) {
        const slot = Number(slotChanged[1])
        const link = hotbarSlotLinks.find((x) => x.item === held(slot))
        if (link && isHotbarLinkActive(link, next)) {
            point(link, slot)
            clearOthers(link.item, slot)
        }
        if (held(slot) === sprinklerItem) releasePlanters(slot)
        release(slot, held(slot))
        return [...changes.values()]
    }

    if (changedId === "AFB_dice") {
        const link = hotbarSlotLinks.find((x) => "AFB_slotD" in x.settings)
        if (!isHotbarLinkActive(link, next)) {
            const slot = Number(next.AFB_slotD)
            //the slot still named here has something other than the new dice in it
            if (slot && (slot === Number(next.sprinkler_slot) || !["none", "other"].includes(held(slot)))) point(link, 0)
            return [...changes.values()]
        }
        const slot = slotOf(link.item) ?? (Number(next.AFB_slotD) === Number(next.sprinkler_slot) ? 0 : undefined)
        if (slot !== undefined) point(link, slot)
        return [...changes.values()]
    }

    const link = hotbarSlotLinks.find((x) => changedId in x.settings)
    if (!link || !isHotbarLinkActive(link, next)) return []
    const slot = Number(next[changedId])
    point(link, slot)
    //0 looks for the item on the hotbar before the inventory, so it can stay where it is
    if (slot) clearOthers(link.item, slot)
    if (link.item === sprinklerItem) releasePlanters(slot)
    if (slot && held(slot) !== link.item) {
        set("profile", `hotbar${slot}_item`, link.item)
        if (next[`hotbar${slot}_from_inventory`]) set("profile", `hotbar${slot}_from_inventory`, false)
        const { every, unit } = boostHotbarItems.find((x) => x.value === link.item)
        if (every) {
            set("profile", `hotbar${slot}_use_every_value`, every)
            set("profile", `hotbar${slot}_use_every_format`, unit)
        }
    }
    if (slot) release(slot, link.item)
    return [...changes.values()]
}

//the slot gathering places the sprinkler from. Every page reads it from this one setting
function sprinklerSlot() {
    const setting = document.getElementById("sprinkler_slot")
    return setting ? Number(getDropdownValue(setting)) : 0
}

//whether the hotbar timers skip this slot, as isSprinklerSlot in hotbar.py does. A slot saved as the sprinkler
//is skipped too, even if Sprinkler Slot names another one
function timersSkipSlot(slot) {
    const item = document.getElementById(`hotbar${slot}_item`)
    if (!item) return false //Boost hasn't loaded yet; it redraws the Hotbar Buff slots when it does
    return slot === sprinklerSlot() || (item.dataset.filled ? item.dataset.saved : getDropdownValue(item)) === sprinklerItem
}

//why a setting can't be saved because it would put something else in the sprinkler's slot, or ""
function sprinklerSlotConflict(settings, id, value) {
    const hotbar = id.match(/^hotbar(\d)_(item|from_inventory)$/)
    const namesSlot = id === "sprouts_magic_bean_slot" || /^planter_hotbar_.+_slot$/.test(id)
        || hotbarSlotLinks.some((link) => link.item !== sprinklerItem && id in link.settings)
    if (!hotbar && !namesSlot) return ""
    if (hotbar) {
        const picksItem = hotbar[2] === "item"
        const item = String(picksItem ? value : settings[`hotbar${hotbar[1]}_item`] ?? "none")
        const fromInventory = picksItem ? settings[`hotbar${hotbar[1]}_from_inventory`] : value
        if (item === sprinklerItem || (fromInventory && item !== "other") || (!picksItem && item === "none")) return ""
    }
    const slot = Number(hotbar ? hotbar[1] : value)
    if (slot !== Number(settings.sprinkler_slot)) return ""
    return `slot ${slot} is your Sprinkler Slot. Move the sprinkler to another slot first.`
}

//Gumdrops and Magic Beans can only be used from the hotbar, so the user has to say where they went
function warnSlotOverlap(settings, id) {
    const hotbar = id.match(/^hotbar(\d)_/)
    const slot = Number(hotbar ? hotbar[1] : settings[id === "AFB_dice" ? "AFB_slotD" : id])
    const item = !settings[`hotbar${slot}_from_inventory`] && boostHotbarItems.find((x) => x.value === settings[`hotbar${slot}_item`])
    if (!item) return
    const names = []
    if (item.value !== "gumdrops" && Number(settings.goo_slot) === slot) names.push("Gumdrop Slot")
    //Magic Beans aren't listed, so "Other" can be them
    if (item.value !== "other" && settings.sprouts_enable && Number(settings.sprouts_magic_bean_slot) === slot) names.push("Magic Bean Slot")
    if (names.length) alert(`${item.name} is now in slot ${slot}, but ${names.join(" and ")} still ${names.length > 1 ? "say" : "says"} ${slot} too. If you use ${names.length > 1 ? "them, change them" : "it, change it"} to the right slot.`)
}

//called after every save. saveSettingNow runs these one at a time, so two quick changes can't read each other's
//half-saved slots
async function syncHotbarSlots(id) {
    const linked = /^hotbar\d_(item|from_inventory)$/.test(id) || id === "AFB_dice" || hotbarSlotLinks.some((x) => id in x.settings)
    if (!linked) return
    const filled = Object.fromEntries(slotArray.map((slot) => [slot, document.getElementById(`hotbar${slot}_item`)?.dataset.filled]))
    try {
        const settings = await loadAllSettings()
        const saved = { [id]: settings[id] }
        for (const [type, key, value] of hotbarSlotChanges(settings, id, filled)) {
            if (!(await saveSettingValue(type, key, value))) break
            saved[key] = value
        }
        loadInputs(saved)
        warnSlotOverlap({ ...settings, ...saved }, id)
    } catch (error) {
        console.error("Could not match the hotbar slots", error)
    }
}

//a slot without an item saved shows the item a slot setting already puts there, such as the default goo slot.
//Nothing is saved until the user changes one of them. Runs in loadInputs, so it can't undo a pick before it is saved
function fillHotbarItems() {
    const dropdowns = slotArray.map((slot) => document.getElementById(`hotbar${slot}_item`))
    if (dropdowns.some((x) => !x)) return
    dropdowns.forEach((dropdown) => {
        if (dropdown.dataset.filled && dropdown.dataset.filled === getDropdownValue(dropdown)) setDropdownValue(dropdown, dropdown.dataset.saved)
        delete dropdown.dataset.filled
    })
    const fill = (dropdown, item) => {
        if (!dropdown.dataset.filled) dropdown.dataset.saved = getDropdownValue(dropdown)
        setDropdownValue(dropdown, item)
        dropdown.dataset.filled = item
    }
    //gathering uses the Sprinkler Slot setting, so the sprinkler is shown there and nowhere else
    dropdowns.forEach((dropdown, i) => {
        const shown = getDropdownValue(dropdown)
        if (isSprinklerSlot(i + 1)) {
            if (shown !== sprinklerItem) fill(dropdown, sprinklerItem)
        } else if (shown === sprinklerItem) fill(dropdown, "none")
    })
    const AFB_dice = document.getElementById("AFB_dice")
    for (const link of hotbarSlotLinks) {
        if (link.item === sprinklerItem || !isHotbarLinkActive(link, { AFB_dice: AFB_dice && getDropdownValue(AFB_dice) })) continue
        const heldAlready = dropdowns.some((x, i) =>
            getDropdownValue(x) === link.item && !document.getElementById(`hotbar${i + 1}_from_inventory`).checked)
        const setting = document.getElementById(Object.keys(link.settings)[0])
        const dropdown = setting && dropdowns[Number(getDropdownValue(setting)) - 1]
        if (heldAlready || !dropdown || getDropdownValue(dropdown) !== "none") continue
        fill(dropdown, link.item)
    }
}

//an item from the inventory is not on the hotbar, so its row can share the sprinkler's number
function isSprinklerSlot(slot) {
    const item = getDropdownValue(document.getElementById(`hotbar${slot}_item`))
    const fromInventory = document.getElementById(`hotbar${slot}_from_inventory`).checked && !hasNoInventoryName(item)
    return slot === sprinklerSlot() && !fromInventory
}

//the macro uses these slots through another setting, whatever Use When says
function isHotbarSlotLinked(slot, item) {
    return hotbarSlotLinks.some((link) => link.item === item && Object.keys(link.settings).some((id) => {
        const setting = document.getElementById(id)
        return setting && Number(getDropdownValue(setting)) === slot
    }))
}

//item: its entry in boostHotbarItems, if one is set. timer: the text in the slot's corner
function drawGameSlot(button, slot, item, name, text, timer, off) {
    const picture = button.querySelector(".game-slot-item")
    const icon = item ? item.icon : ""
    if (picture.dataset.icon !== icon) {
        picture.innerHTML = icon && `<img src="${icon}" alt="" draggable="false">`
        picture.dataset.icon = icon
    }
    button.classList.toggle("off", off)
    button.querySelector("i").textContent = timer
    button.querySelector(".game-slot-name").textContent = name
    button.querySelector("small").textContent = text
    button.title = `Slot ${slot}: ${name}${text ? ` (${text})` : ""}`
    button.setAttribute("aria-label", button.title)
}

//draw the hotbar the way the game does, and say on the cards what is set
function updateBoostHotbarIcons() {
    let used = 0
    for (const slot of slotArray) {
        const dropdown = document.getElementById(`hotbar${slot}_item`)
        const button = document.getElementById(`boost-slot-${slot}`)
        if (!dropdown || !button) continue
        const itemValue = getDropdownValue(dropdown)
        const item = boostHotbarItems.find((x) => x.value === itemValue)
        const when = document.getElementById(`hotbar${slot}_use_when`)
        const whenValue = getDropdownValue(when)
        const fromInventory = document.getElementById(`hotbar${slot}_from_inventory`)
        const linked = !fromInventory.checked && isHotbarSlotLinked(slot, itemValue)
        const sprinkler = isSprinklerSlot(slot)
        const never = sprinkler || whenValue === "never"
        if (!never || linked) used++

        const name = item ? item.name : never ? "Empty" : "No item set"
        const whenText = !never ? when.querySelector(".select-area").children[0].textContent.trim() : sprinkler ? "Used by Gather" : linked ? "Item slot" : item ? "Never" : ""
        const every = document.getElementById(`hotbar${slot}_use_every_value`).value
        const unit = getDropdownValue(document.getElementById(`hotbar${slot}_use_every_format`)).charAt(0)
        drawGameSlot(button, slot, item, name, whenText, never || whenValue === "boost" ? "" : `${every}${unit}`, never && !linked)

        document.getElementById(`boost-hotbar-slot-${slot}-panel`).classList.toggle("sprinkler-slot", sprinkler)

        //From Inventory needs an item that can be searched for by name
        fromInventory.closest("form").style.display = hasNoInventoryName(itemValue) ? "none" : ""
    }
    const role = document.getElementById("account_role")
    describeCard("boost-hotbar", `${used} of 7 slots used`)
    describeCard("boost-item-slots", "Sprinkler, goo, glitter")
    if (typeof updateHotbarBuffSlots === "function") updateHotbarBuffSlots()
    updateSlotPickers()
    if (role) describeCard("boost-account-role", role.querySelector(".select-area").children[0].textContent.trim())
}

//every slot setting shows what is on the hotbar. Only the sprinkler can be in the sprinkler's slot
function updateSlotPickers() {
    const sprinkler = sprinklerSlot()
    const items = slotArray.map((slot) => {
        const value = getDropdownValue(document.getElementById(`hotbar${slot}_item`))
        const fromInventory = document.getElementById(`hotbar${slot}_from_inventory`).checked && !hasNoInventoryName(value)
        return fromInventory ? undefined : boostHotbarItems.find((x) => x.value === value)
    })
    document.querySelectorAll(".choice-slots").forEach((picker) => {
        const forSprinkler = picker.id === "sprinkler_slot"
        picker.querySelectorAll(".option").forEach((option) => {
            const slot = Number(option.dataset.value)
            if (!slot) return
            const icon = items[slot - 1]?.icon || ""
            const picture = option.querySelector("img")
            if (picture.getAttribute("src") !== icon) {
                if (icon) picture.src = icon
                else picture.removeAttribute("src")
                picture.hidden = !icon
            }
            const blocked = !forSprinkler && slot === sprinkler
            option.setAttribute("aria-disabled", blocked)
            option.title = `Slot ${slot}: ${blocked ? "used by your sprinkler" : items[slot - 1]?.name || "Empty"}`
            option.setAttribute("aria-label", option.title)
        })
    })
}

function hasNoInventoryName(itemValue) {
    return ["", "none", "other", "sprinkler builder"].includes(itemValue)
}

//save the picked item and set the slot's timer to the item's buff time. The timer can still be edited afterwards.
async function pickBoostHotbarItem(dropdown) {
    delete dropdown.dataset.filled
    const item = boostHotbarItems.find((x) => x.value === getDropdownValue(dropdown))
    if (!(await saveSetting(dropdown, "profile"))) return
    updateBoostHotbarIcons()
    const slot = dropdown.id.match(/\d+/)[0]
    const fromInventory = document.getElementById(`hotbar${slot}_from_inventory`)
    if (fromInventory && fromInventory.checked && hasNoInventoryName(item ? item.value : "")) {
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
    updateBoostHotbarIcons()
}

//an item shown because of a slot setting isn't saved yet, and From Inventory needs it
async function toggleHotbarInventory(checkbox) {
    const dropdown = document.getElementById(checkbox.id.replace("from_inventory", "item"))
    if (dropdown.dataset.filled) {
        const item = dropdown.dataset.filled
        delete dropdown.dataset.filled
        if (!(await saveSettingValue("profile", dropdown.id, item))) return
    }
    await saveSetting(checkbox, "profile")
    updateBoostHotbarIcons()
}

function switchBoostHotbarSlot(slot) {
    switchHotbarSlot("boost-hotbar", `boost-slot-${slot}`, `boost-hotbar-slot-${slot}-panel`)
    document.querySelector("#boost-hotbar-tab .split-settings").scrollTo(0, 0)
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
    openSplitPage("boost", document.getElementById(getActiveSubtab("activeBoostSubtab", "boost-hotbar")))
    // Backend refreshes reload this tab while it is open; keep the slot the user selected.
    const activeSlot = document.querySelector(".boost-hotbar-slot.active")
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
.load("../htmlImports/tabs/boost.html", () => {
    document.querySelectorAll("#boost-placeholder .split-settings").forEach(watchSections)
    return loadBoost()
}) //load boost tab
.on("change", "input[role=switch]", refreshTaskCards)
.on("click", ".boost-tab-item", (event) => {
    openSplitPage("boost", event.currentTarget)
    if (event.currentTarget.id === "boost-tad-alt-sync") refreshTadAltStatus()
}) //navigate between tabs
