const planters = Object.keys(planterIcons).filter((x) => x !== "none")
const planterArray = toImgArray(planterIcons)
const fields = Object.keys(fieldNectarIcons).filter((x) => x !== "none")
const fieldNectarArray = toImgArray(fieldNectarIcons, true)
const nectars = Object.keys(nectarIcons)
const nectarArray = toImgArray(nectarIcons)

const planterSlots = [1, 2, 3]
const planterCells = [1, 2, 3, 4, 5].flatMap((cycle) => planterSlots.map((slot) => `cycle${cycle}_${slot}`))

const planterDropIcons = {
    loaded_dice: "loaded_dice",
    super_smoothie: "super_smoothie",
    caustic_wax: "caustic_wax",
    swirled_wax: "swirled_wax",
    neonberry: "neonberry",
    bitterberry: "bitterberry",
    glue: "glue",
    oil: "oil",
    enzymes: "enzymes",
    red_extract: "red_extract",
    blue_extract: "blue_extract",
    stingers: "../items/tasks/stinger",
}

const planterName = (key) => (key === "heat-treated" ? "Heat-Treated" : toTitleCase(key.replaceAll("_", " ")))
//the short name for places with little room
const planterShortName = (key) => (key === "planter_of_plenty" ? "Plenty" : planterName(key))
//settings store "blue clay", the icons and other settings use "blue_clay"
const planterKey = (value) => String(value || "none").replaceAll(" ", "_")
const planterPicture = (icon) => `<img src="./assets/icons/${icon}.png" alt="" draggable="false">`
const fieldPicture = (field) => itemIcon(TASK_ICONS, `gather_${field}`, field)

/*
=============================================
Building the pages
=============================================
*/

function planterRowHTML(id, title, desc, control, hint = ""){
    return `<form class="planter-row" onsubmit="return false">
        <div><label for="${id}">${title}</label><p>${desc}</p>${hint}</div>
        ${control}
    </form>`
}

function planterTextboxHTML(id, inputType, inputLimit, name, triggerFunction = saveProfileTriggerFunction){
    return `<input type="text" id="${id}" class="poppins-regular textbox" aria-label="${name}" data-input-type="${inputType}" data-input-limit="${inputLimit}" onkeypress="return textboxRestriction(this, event)" onchange="${triggerFunction}">`
}

function planterDropdownHTML(id, data, triggerFunction = saveProfileTriggerFunction, label = ""){
    return buildInput(id, { name: "dropdown", data, triggerFunction, label })
}

function planterResetHTML(id, triggerFunction){
    return `<button type="button" id="${id}" class="bar-button" onclick="${triggerFunction}">Reset</button>`
}

const planterSection = (html) => `<div class="poppins-medium standard-container">${html}</div>`

//the hotbar slot of a planter is on a page of its own in Manual and with the planter in Auto
function planterHotbarSlotHTML(id, planter){
    return buildInput(id, slotPickerType(`${planterName(planter)} hotbar slot`, "Inventory")).replace("<div", `<div data-setting-id="planter_hotbar_${planter}_slot"`)
}

function planterCellPanelHTML(cell){
    const [, cycle, slot] = cell.match(/cycle(\d)_(\d)/)
    return `<div class="poppins-medium standard-container" data-cell-panel="${cell}" hidden>
        <h2>Cycle ${cycle}, Slot ${slot}</h2>
        ${planterRowHTML(`${cell}_planter`, "Planter", "None leaves this slot out", planterDropdownHTML(`${cell}_planter`, planterArray))}
        ${planterRowHTML(`${cell}_field`, "Field", "None leaves this slot out. The icon is the nectar the field gives", planterDropdownHTML(`${cell}_field`, fieldNectarArray))}
        ${planterRowHTML(`${cell}_gather`, "Gather in Planter Field", "The field's gather settings match those in the Gather tab", switchHTML(`${cell}_gather`, "Gather in Planter Field"))}
        ${planterRowHTML(`${cell}_glitter`, "Glitter", "Use Glitter when placing a planter. Speeds up planter growth by 25%", switchHTML(`${cell}_glitter`, "Glitter"))}
    </div>`
}

function planterCyclesHTML(){
    const rows = planterCells.map((cell, i) => {
        const cycle = i / 3 + 1
        const name = i % 3 ? "" : `<b data-cycle="${cycle}"><span class="long-label">Cycle ${cycle}</span><span class="short-label">${cycle}</span></b>`
        return `${name}<button type="button" class="planter-cell" data-cell="${cell}"></button>`
    }).join("")
    return planterSection(`<p>Each cycle places up to 3 planters at once. Click a slot to change it.</p>
        <div id="planter-grid">
            <span></span>${planterSlots.map((slot) => `<em>Slot ${slot}</em>`).join("")}
            ${rows}
        </div>`) + planterCells.map(planterCellPanelHTML).join("")
}

function planterHarvestHTML(mode){
    const auto = mode === "auto"
    const id = (name) => `${mode}_planters_${name}`
    const toggle = (toggleId, title, desc, trigger) => planterRowHTML(toggleId, title, desc, switchHTML(toggleId, title, trigger))
    return planterSection([
        toggle(id("collect_full"), "Harvest When Full", "Collect the planters when they are fully grown"),
        auto ? toggle(id("collect_auto"), "Auto Harvest", "Let the macro decide when to harvest planters to keep your nectars up") : "",
        subSettingsHTML(auto ? { auto_planters_collect_full: false, auto_planters_collect_auto: false } : { manual_planters_collect_full: false },
            planterRowHTML(id("collect_every"), "Harvest Every", `Hours ${auto ? "a planter can grow for" : "between cycles"}. 2 to 3 is recommended`,
                planterTextboxHTML(id("collect_every"), "float", 4, "Harvest Every"))),
        auto ? planterRowHTML("auto_max_planters", "Max Planters", "Most planters to have placed at once", planterTextboxHTML("auto_max_planters", "int", 1, "Max Planters")) : "",
        auto ? toggle(id("gather"), "Gather in Planter Fields", "Gather in the planter's field right after placing it, so it collects while the planter grows", "toggleAutoPlantersGather(this.checked)") : "",
        toggle(id("collect_loot"), "Collect Planter Loot", "Collect tokens dropped after harvesting planters. Turn this off to harvest planters without sweeping up loot"),
        toggle(id("check"), "Planter Check", "Check the inventory after looting planters to make sure the planter was collected"),
        toggle(`${mode}_planter_timers_hold`, "Hold Planter Timers", "Stop the timers while the macro is paused, stopped or closed, instead of letting them run. Real planters only stop growing while you are out of the game, so turn this on only if you leave Bee Swarm whenever the macro isn't running and don't use an Offline Voucher"),
        planterRowHTML(`${mode}-planters-reset-btn`, "Clear Planter Timers", "Resets the macro's tracking data for the planters",
            planterResetHTML(`${mode}-planters-reset-btn`, auto ? "resetAutoPlantersTimersAll()" : "clearManualPlantersData()")),
    ].join(""))
}

function planterHotbarSlotsHTML(){
    return planterSection(`<p>The planters in your cycles. Inventory searches for the planter instead of pressing a slot.</p>
        <p id="planter-hotbar-empty">No planters in your cycles yet.</p>
        <div class="planter-hotbar-tiles">${planters.map((planter) => `<div class="planter-hotbar-tile" data-hotbar-planter="${planter}">
            ${planterPicture(planterIcons[planter])}
            <span>${planterShortName(planter)}</span>
            ${planterHotbarSlotHTML(`manual_planter_hotbar_${planter}`, planter)}
        </div>`).join("")}</div>`)
}

function planterNectarsHTML(){
    return planterSection(`<p>The macro keeps each nectar above its percentage. The first one is the most important. Drag to reorder.</p>
        <div id="auto-nectar-priority">${nectars.map((_, i) => `<div class="planter-nectar" data-nectar-index="${i}">
            <div role="button" tabindex="0" class="planter-nectar-handle" draggable="true" title="Drag to reorder, or use the arrow keys"><b>${i + 1}</b><img src="./assets/icons/${nectarIcons[nectars[i]]}.png" alt="" draggable="false"></div>
            ${planterDropdownHTML(`auto_priority_${i}_nectar`, nectarArray, "swapPlanterNectar(this)", `Nectar ${i + 1}`)}
            <small></small>
            <div class="planter-nectar-min"><span class="long-label">Keep above</span><span class="short-label">Min</span><span>${planterTextboxHTML(`auto_priority_${i}_min`, "int", 3, `Nectar ${i + 1} minimum percent`)} %</span></div>
        </div>`).join("")}</div>
        ${planterRowHTML("auto_preset", "Presets", "Recommended nectar priority and fields for your hive color", `<div class="preset-controls">${planterResetHTML("auto_preset_reset", "changePreset(document.getElementById('auto_preset'))")}${planterDropdownHTML("auto_preset", ["Blue", "Red", "White", "Custom"], "changePreset(this)")}</div>`, `<small id="auto_preset_note" aria-live="polite" hidden></small>`)}
        ${planterRowHTML("auto_upkeep_nectars", "Nectars to Upkeep", "How many nectars from the top of the list get planters (1-5). Lower it if you can't keep all 5 up", planterTextboxHTML("auto_upkeep_nectars", "int", 1, "Nectars to Upkeep"))}`)
        + planterSection(`<h2>Nectar Types</h2>${planterSheetHTML("nectar", "Nectar Types Cheat Sheet")}`)
}

const planterSheetHTML = (file, name) => `<img src="./assets/cheatsheet/${file}.webp" alt="${name}" class="zoomable-image planter-sheet" loading="lazy" decoding="async">`

function fieldStampHTML(id, field) {
    const nectar = fieldNectarIcons[field]
    const description = `${planterName(nectar)} Nectar`
    return `<label class="planter-stamp" for="${id}" title="${description}">
        <input type="checkbox" id="${id}" onchange="${saveProfileTriggerFunction}">
        <span class="planter-stamp-art">
            ${fieldPicture(field)}
            <span class="planter-stamp-nectar"><img src="./assets/icons/${nectar}.png" alt="${description}" draggable="false"></span>
        </span>
        <span>${planterName(field)}</span>
    </label>`
}

function allowedPlantersHTML(){
    const tiles = planters.map((planter) => `<form class="planter-tile" data-planter="${planter}" onsubmit="return false">
        <button type="button" class="planter-tile-open" aria-label="${planterName(planter)} fields and hotbar slot"></button>
        ${planterPicture(planterIcons[planter])}
        <div><label>${planterShortName(planter)}</label><p></p></div>
        ${switchHTML(`auto_planter_${planter}`, planterName(planter))}
    </form>`).join("")
    const panels = planters.map((planter) => `<div class="poppins-medium standard-container" data-planter-panel="${planter}" hidden>
        <h2>${planterName(planter)}</h2>
        ${planterRowHTML(`planter_hotbar_${planter}_slot`, "Hotbar Slot", "Inventory searches for it instead of pressing a slot", planterHotbarSlotHTML(`planter_hotbar_${planter}_slot`, planter))}
        <h3>Fields it can go in</h3>
        <div class="planter-stamps">${fields.map((field) => fieldStampHTML(`auto_planter_${planter}_field_${field}`, field)).join("")}</div>
    </div>`).join("")
    return planterSection(`<p>The macro picks from the planters that are on. Click one to choose its fields and hotbar slot.</p>
        <div class="planter-tiles">${tiles}</div>`) + panels
}

function allowedFieldsHTML(){
    return planterSection(`<p>Fields the macro can plant in. A planter's own fields can narrow this further.</p>
        <div id="auto-allowed-fields" class="planter-stamps">${fields.map((field) => `<form onsubmit="return false">${fieldStampHTML(`auto_field_${field}`, field)}</form>`).join("")}</div>
        ${planterRowHTML("auto_degradation_weight", "Degradation Weight", "When choosing a field, count its degradation this many times worse, so planters spread across more fields for more loot. Doesn't change how long planters grow", planterTextboxHTML("auto_degradation_weight", "float", 4, "Degradation Weight"))}`)
}

function planterBonusLootHTML(){
    const drop = (id, setting, title, desc) => planterRowHTML(id, title, desc, switchHTML(id, title).replace("<input", `<input data-setting-id="${setting}"`),
        `<p id="${id}_hint" hidden>To turn this on, first turn on a planter that gives one of these drops.</p>`)
    return planterSection(
        drop("auto_drops_bonus_loot", "planter_bonus_loot", "Bonus Loot", "Plant the pairs and field orders that drop other loot, like Glue, Oil, Blue Extract, Neonberries and a daily Loaded Dice, when their cooldown is up. These go before the other planters and grow fully. Uses the planters and fields you allowed")
        + drop("auto_drops_monthly_waxes", "planter_monthly_waxes", "Monthly Waxes", "Plant the planter and field pairs that drop a Caustic or Swirled Wax when their cooldown is up. These go before the other planters and grow fully. Uses the planters and fields you allowed")
        + planterRowHTML("planter_drops_after_nectar", "Nectar Targets First", "Only plant for Bonus Loot and Monthly Waxes once every nectar you keep up has reached its target", switchHTML("planter_drops_after_nectar", "Nectar Targets First")))
        + planterSection(`<h2>Drop ranking</h2><p id="planter-drop-hint"></p>
            <ol id="planter-drop-ranking"></ol>
            ${planterDropdownHTML("planter-drop-add", [], "addPlanterDrop(getDropdownValue(this))", "Add a drop")}`)
        + planterSection(planterRowHTML("drop-cooldowns-button", "Drop Cooldowns", "Tell the macro which waxes and other drops you already collected yourself, so it doesn't plant for them too early",
            `<button type="button" id="drop-cooldowns-button" class="bar-button" onclick="openDropCooldowns()">Set</button>`))
        + planterSection(`<h2>Wax from planters</h2>${planterSheetHTML("planters", "Wax from Planters Cheat Sheet")}`)
}

const planterRules = [
    { label: "Always", value: "always" },
    { label: "Protect nectar only", value: "nectar" },
    { label: "Spare time only", value: "leftover" },
]
const planterSchedules = [
    { label: "Harvest settings", value: "default" },
    { label: "Every X hours", value: "timer" },
    { label: "At set times", value: "clock" },
]

function planterRulesHTML(){
    const save = "savePlanterPlanSetting(this)"
    const cards = planterSlots.map((slot) => {
        const id = `planter_slot${slot}`
        return `<div class="planter-plan" role="group" aria-label="Slot ${slot}">
            <h3>Slot ${slot}</h3>
            <span>Place and harvest</span>
            ${planterDropdownHTML(`${id}_rule`, planterRules, save)}
            <span>Harvest schedule</span>
            ${planterDropdownHTML(`${id}_schedule`, planterSchedules, save)}
            ${planterTextboxHTML(`${id}_hours`, "float", 4, `Slot ${slot} hours between harvests`, save)}
            <input type="text" id="${id}_times" class="poppins-regular textbox" data-input-type="string" placeholder="8:00, 8:30pm" aria-label="Slot ${slot} harvest times of day" onchange="${save}">
            <small id="${id}_note"></small>
            <small id="${id}_times_note" aria-live="polite" hidden></small>
        </div>`
    }).join("")
    return planterSection(`<p>Choose when each planter slot is used and when it is harvested. A schedule sets the harvest time when the planter is placed, so changes apply from the next planter.</p>
        <div class="planter-plans">${cards}</div>
        <p>Set times can be 24-hour (20:30) or AM/PM (8:30pm). Bonus Loot planters always grow fully.</p>
        ${planterRowHTML("planter_rule_nectar", "Protect Nectar Below", "Nectar %. Used by slots set to only protect a nectar", planterTextboxHTML("planter_rule_nectar", "float", 5, "Protect nectar below percent", save))}
        ${planterRowHTML("planter_schedule_restart", "Restart Timers on Harvest", `For "Every X hours". On: the hours count from each new planter. Off: a late harvest keeps the original rhythm`, switchHTML("planter_schedule_restart", "Restart Timers on Harvest"))}`)
}

function planterOffHTML(){
    const choice = (mode, icon, name, desc) => `<button type="button" data-planter-mode="${mode}"><img src="./assets/${icon}.png" alt="" draggable="false"><b>${name}</b><span>${desc}</span></button>`
    return planterSection(`<p>The macro won't plant or harvest anything. Pick a mode to start.</p>
        <div class="planter-off">
            ${choice(1, "items/tasks/planter", "Manual", "You choose the planter and field for each slot, in up to 5 cycles.")}
            ${choice(2, "icons/comforting", "Auto", "The macro picks planters and fields to keep your nectars up.")}
        </div>`)
}

function buildPlanterPages(){
    for (const [id, html] of [
        ["off", planterOffHTML()],
        ["cycles", planterCyclesHTML()],
        ["manual-harvest", planterHarvestHTML("manual")],
        ["hotbar-slots", planterHotbarSlotsHTML()],
        ["nectars", planterNectarsHTML()],
        ["allowed", allowedPlantersHTML()],
        ["fields", allowedFieldsHTML()],
        ["auto-harvest", planterHarvestHTML("auto")],
        ["bonus-loot", planterBonusLootHTML()],
        ["rules", planterRulesHTML()],
        ["forecast", planterSection(`<div id="planter-forecast" aria-live="polite"></div>`)],
    ]) splitPanel(`planters-${id}`, { docs: "using-the-macro/planters" }).innerHTML = html
    //these two are one setting for both modes
    for (const mode of ["manual", "auto"]){
        document.getElementById(`${mode}_planters_collect_loot`).dataset.settingId = "planters_collect_loot"
        document.getElementById(`${mode}_planter_timers_hold`).dataset.settingId = "planter_timers_hold"
    }
    //only one of these can be on
    document.getElementById("auto_planters_collect_full").dataset.inputBind = "auto_planters_collect_auto"
    document.getElementById("auto_planters_collect_auto").dataset.inputBind = "auto_planters_collect_full"
}

/*
=============================================
Showing what is set
=============================================
*/

//false until the settings are on the page, so nothing is drawn from empty inputs
let planterPageReady = false
let openPlanterCell = "cycle1_1"
let openPlanter = ""

const planterChecked = (id) => document.getElementById(id).checked
const planterValue = (id) => planterKey(getDropdownValue(document.getElementById(id)))
const planterNumber = (id) => Number(document.getElementById(id).value)

//the inputs hold the settings, and everything else on the page is drawn from them
function updatePlanterPage(){
    if (!planterPageReady) return
    showPlanterMode()
    showPlanterCells()
    showAllowedPlanters()
    showPlanterNectars()
    showPlanterPreset()
    updatePlanterDropToggles()
    updatePlanterCards()
}

//show the pages of the mode, starting on its first one
function showPlanterMode(){
    const page = document.querySelector(".planters-page")
    const mode = document.getElementById("planters_mode").value
    const loading = page.dataset.mode === undefined
    if (page.dataset.mode === mode) return
    page.dataset.mode = mode
    page.querySelectorAll(".planter-modes button").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.planterMode === mode)))
    const cards = Array.from(page.querySelectorAll(".planters-tab-item"))
    cards.forEach((card) => {
        card.hidden = !card.dataset.modes.includes(mode)
        card.classList.remove("active")
        document.getElementById(`${card.id}-tab`).style.display = "none"
    })
    document.getElementById("planters-off-tab").style.display = mode === "0" ? "flex" : "none"
    const shown = cards.filter((card) => !card.hidden)
    const saved = loading && shown.find((card) => card.id === localStorage.getItem("activePlantersSubtab"))
    if (shown.length) openSplitPage("planters", saved || shown[0])
}

function showPlanterCells(){
    for (const cell of planterCells){
        const button = document.querySelector(`[data-cell="${cell}"]`)
        const planter = planterValue(`${cell}_planter`)
        const field = planterValue(`${cell}_field`)
        const names = [planter === "none" ? "No planter" : planterShortName(planter), field === "none" ? "No field" : planterName(field)]
        const empty = planter === "none" && field === "none"
        const open = cell === openPlanterCell
        const label = `${cell.replace(/cycle(\d)_(\d)/, "Cycle $1, Slot $2")}: ${empty ? "empty" : names.join(", ")}`
        button.innerHTML = empty ? "+" : `<span class="planter-cell-picture">${field === "none" ? "" : fieldPicture(escapeHtml(field))}${planter === "none" ? "" : planterPicture(planterIcons[planter])}</span>
            <span class="planter-cell-text"><span>${escapeHtml(names[0])}</span><small>${escapeHtml(names[1])}</small></span>`
        button.classList.toggle("empty", empty)
        button.classList.toggle("active", open)
        button.setAttribute("aria-pressed", String(open))
        button.setAttribute("aria-label", label)
        button.title = label
        document.querySelector(`[data-cell-panel="${cell}"]`).hidden = !open
    }
    document.querySelectorAll("#planter-grid [data-cycle]").forEach((name) => name.classList.toggle("unused", !isPlanterCycleUsed(name.dataset.cycle)))

    const used = getCyclePlanters()
    document.querySelectorAll("[data-hotbar-planter]").forEach((tile) => { tile.hidden = !used.includes(tile.dataset.hotbarPlanter) })
    document.getElementById("planter-hotbar-empty").hidden = used.length > 0
}

//a slot needs both a planter and a field
const isPlanterCycleUsed = (cycle) => planterSlots.some((slot) =>
    planterValue(`cycle${cycle}_${slot}_planter`) !== "none" && planterValue(`cycle${cycle}_${slot}_field`) !== "none")

function getCyclePlanters(){
    const used = planterCells.map((cell) => planterValue(`${cell}_planter`))
    return planters.filter((planter) => used.includes(planter))
}

function showAllowedPlanters(){
    if (!openPlanter) openPlanter = planters.find((planter) => planterChecked(`auto_planter_${planter}`)) || planters[0]
    for (const planter of planters){
        const tile = document.querySelector(`[data-planter="${planter}"]`)
        const panel = document.querySelector(`[data-planter-panel="${planter}"]`)
        const count = panel.querySelectorAll(".planter-stamps input:checked").length
        const slot = planterValue(`planter_hotbar_${planter}_slot`)
        const open = planter === openPlanter
        tile.querySelector("p").textContent = `${count === fields.length ? "All" : count || "No"} field${count === 1 ? "" : "s"}${slot === "0" ? "" : `, slot ${slot}`}`
        tile.classList.toggle("off", !planterChecked(`auto_planter_${planter}`))
        tile.classList.toggle("active", open)
        tile.querySelector(".planter-tile-open").setAttribute("aria-pressed", String(open))
        panel.hidden = !open
    }
}

//the last nectar reading, as {nectar: percent}
let planterNectarNow = {}

function showPlanterNectars(){
    document.querySelectorAll(".planter-nectar").forEach((card, i) => {
        const nectar = planterValue(`auto_priority_${i}_nectar`)
        const now = planterNectarNow[nectar]
        const handle = card.querySelector(".planter-nectar-handle")
        const name = planterName(nectar)
        if (nectarIcons[nectar]) handle.querySelector("img").src = `./assets/icons/${nectarIcons[nectar]}.png`
        handle.setAttribute("aria-label", `Move ${name}, number ${i + 1}`)
        card.querySelector("small").textContent = now === undefined ? "" : `${Math.round(now)}% now`
        card.classList.toggle("low", now < planterNumber(`auto_priority_${i}_min`))
    })
}

//what each card on the left says is set
function updatePlanterCards(){
    const harvest = (mode) => {
        if (planterChecked(`${mode}_planters_collect_full`)) return "When full"
        if (mode === "auto" && planterChecked("auto_planters_collect_auto")) return "Chosen by the macro"
        const hours = planterNumber(`${mode}_planters_collect_every`)
        return `Every ${hours === 1 ? "hour" : `${hours} hours`}`
    }
    const used = getCyclePlanters()
    const onHotbar = used.filter((planter) => planterValue(`planter_hotbar_${planter}_slot`) !== "0").length
    const changed = planterSlots.filter((slot) => planterValue(`planter_slot${slot}_rule`) !== "always" || planterValue(`planter_slot${slot}_schedule`) !== "default").length
    const drops = planterChecked("auto_drops_bonus_loot") || planterChecked("auto_drops_monthly_waxes")
    const upkeep = Math.max(1, Math.min(nectars.length, planterNumber("auto_upkeep_nectars")))
    const states = {
        "cycles": `${[1, 2, 3, 4, 5].filter(isPlanterCycleUsed).length} of 5 used`,
        "manual-harvest": harvest("manual"),
        "hotbar-slots": used.length ? `${onHotbar} of ${used.length} on the hotbar` : "No planters yet",
        "nectars": `Keeping up ${upkeep}`,
        "allowed": `${planters.filter((planter) => planterChecked(`auto_planter_${planter}`)).length} of ${planters.length} on`,
        "fields": `${fields.filter((field) => planterChecked(`auto_field_${field}`)).length} of ${fields.length} allowed`,
        "auto-harvest": harvest("auto"),
        "bonus-loot": drops ? `On${planterDropOrder.length ? `, ${planterDropOrder.length} drop${planterDropOrder.length === 1 ? "" : "s"} ranked` : ""}` : "Off",
        "rules": changed ? `${changed} slot${changed === 1 ? "" : "s"} changed` : "Same for all slots",
        "forecast": planterReadAgo === undefined ? "No reading yet" : `Read ${planterReadAgo}`,
    }
    for (const [id, state] of Object.entries(states)) describeCard(`planters-${id}`, state)
}

/*
=============================================
Changing settings
=============================================
*/

async function changePlanterMode(){
    updatePlanterPage()
    await saveSetting(document.getElementById("planters_mode"), "profile")
    //the forecast is made from the saved mode
    refreshPlanterForecast()
}

const readPlanterNectars = () => nectars.map((_, i) => ({
    nectar: getDropdownValue(document.getElementById(`auto_priority_${i}_nectar`)),
    min: planterNumber(`auto_priority_${i}_min`),
}))

function savePlanterNectars(order){
    return savePlanterValues(Object.assign({}, ...order.map(({ nectar, min }, i) => ({
        [`auto_priority_${i}_nectar`]: nectar,
        [`auto_priority_${i}_min`]: min,
    }))), "The nectar order")
}

async function savePlanterValues(values, name){
    loadInputs(values)
    const save = eel.saveDictProfileSettings(values)()
    settingSaves = Promise.allSettled([settingSaves, save])
    try {
        await save
    } catch (error) {
        const saved = await loadSettings()
        loadInputs(Object.fromEntries(Object.keys(values).map((id) => [id, saved[id]])))
        alert(`${name} was not saved: ${error?.errorText || error}`)
    }
}

//a nectar keeps its percentage when it moves
function movePlanterNectar(from, to){
    if (from === to || !nectars[to]) return
    const order = readPlanterNectars()
    order.splice(to, 0, ...order.splice(from, 1))
    savePlanterNectars(order)
}

//picking a nectar trades places with the one that was there
function swapPlanterNectar(ele){
    const order = readPlanterNectars()
    const index = Number(ele.id.match(/\d/)[0])
    const other = order.findIndex((x, i) => i !== index && x.nectar === order[index].nectar)
    const missing = nectars.filter((nectar) => !order.some((x) => x.nectar === nectar))
    if (other === -1 || missing.length !== 1) return saveSetting(ele, "profile")
    order[other].nectar = missing[0]
    const min = order[other].min
    order[other].min = order[index].min
    order[index].min = min
    savePlanterNectars(order)
}

//the planters that can give each kind of drop, as {setting: [planter]}
let planterDropPlanters = {}

//a planter drop can only be turned on while one of the planters it uses is selected
function updatePlanterDropToggles(){
    for (const [settingId, names] of Object.entries(planterDropPlanters)){
        const box = document.querySelector(`input[data-setting-id="${settingId}"]`)
        const unavailable = !names.some((name) => planterChecked(`auto_planter_${name}`)) && !box.checked
        box.disabled = unavailable
        document.getElementById(`${box.id}_hint`).hidden = !unavailable
    }
}

async function savePlanterPlanSetting(ele){
    updatePlanterScheduleInputs()
    await saveSetting(ele, 'profile')
    updatePlanterScheduleInputs()
    refreshPlanterForecast()
}

//show only the input the slot's schedule uses, and what the slot will do
function updatePlanterScheduleInputs(){
    const rules = {
        always: "Placed and harvested as usual.",
        nectar: `Waits until the field's nectar is under ${planterNumber("planter_rule_nectar")}%.`,
        leftover: "Waits until no other task is ready.",
    }
    for (const slot of planterSlots){
        const kind = planterValue(`planter_slot${slot}_schedule`)
        document.getElementById(`planter_slot${slot}_hours`).hidden = kind !== "timer"
        document.getElementById(`planter_slot${slot}_times`).hidden = kind !== "clock"
        document.getElementById(`planter_slot${slot}_note`).textContent = rules[planterValue(`planter_slot${slot}_rule`)] || ""
        updatePlanterTimesNote(slot, kind === "clock")
    }
}

//say which set times were understood, as the macro reads them
async function updatePlanterTimesNote(slot, shown){
    const note = document.getElementById(`planter_slot${slot}_times_note`)
    note.hidden = !shown
    if (!shown) return
    const input = document.getElementById(`planter_slot${slot}_times`)
    const text = input.value
    const {times, unread} = await eel.readPlanterTimes(text)()
    if (input.value !== text) return
    const parts = []
    if (times.length) parts.push(`Harvests at ${times.join(", ")}.`)
    if (unread.length) parts.push(`Couldn't read "${unread.join('", "')}".`)
    if (!times.length) parts.push("No time is set, so this slot uses the harvest settings.")
    note.textContent = parts.join(" ")
}

function formatForecastTime(seconds){
    if (seconds <= 0) return "Ready now"
    const minutes = Math.ceil(seconds / 60)
    const hours = Math.floor(minutes / 60)
    return hours ? `In ${hours}h ${minutes % 60}m` : `In ${minutes}m`
}

//how long ago the nectar was read, undefined before the first reading
let planterReadAgo

async function refreshPlanterForecast(){
    const box = document.getElementById("planter-forecast")
    if (!box || document.getElementById("planters_mode").value == 0) return
    const data = await eel.getPlanterForecast()()
    if (data){
        const minutesAgo = Math.floor(data.readAgo / 60)
        planterReadAgo = minutesAgo < 1 ? "just now" : `${minutesAgo} min ago`
        const heads = data.steps.map((step) => {
            const icon = planterIcons[planterKey(step.planter)]
            return `<th scope="col">${icon ? planterPicture(icon) : ""}After ${planterShortName(planterKey(step.planter))}<small>${planterName(step.field)}, ${formatForecastTime(step.seconds)}</small></th>`
        }).join("")
        const rows = Object.keys(data.now).map((nectar) => {
            const percents = [data.now[nectar], ...data.steps.map((step) => step.nectar[nectar])].map(Math.round)
            return `<tr>
                <th scope="row">${nectarIcons[nectar] ? planterPicture(nectarIcons[nectar]) : ""}${planterName(nectar)}</th>
                ${percents.map((percent, i) => `<td${percent > percents[i - 1] ? ` class="up"` : ""}>${percent}%</td>`).join("")}
            </tr>`
        }).join("")
        box.innerHTML = `<table class="planter-forecast-table">
                <tr><td></td><th scope="col">Now</th>${heads}</tr>${rows}
            </table>
            <p>Estimated from the nectar the macro read ${planterReadAgo}. It assumes each planter is harvested on time.</p>`
    } else {
        planterReadAgo = undefined
        box.innerHTML = "<p>No nectar reading yet. The macro takes one while it runs planters.</p>"
    }
    planterNectarNow = data ? data.now : {}
    if (!planterPageReady) return
    showPlanterNectars()
    updatePlanterCards()
}
setInterval(() => {
    if (document.querySelector(".planters-page")?.offsetParent) refreshPlanterForecast()
}, 60000)

let planterDrops = []
let planterDropOrder = []
//the order last known to be on disk
let savedPlanterDropOrder = []
//false while another profile's ranking may still be on screen
let planterDropsReady = false

function renderPlanterDropRanking(){
    const names = Object.fromEntries(planterDrops.map(drop => [drop.id, drop.name]))
    planterDropOrder = planterDropOrder.filter(id => names[id])
    document.getElementById("planter-drop-hint").textContent = planterDropOrder.length
        ? "Bonus Loot and Monthly Waxes only plant for the drops on this list, highest first. A chain that has already started is finished before the rest."
        : "Bonus Loot and Monthly Waxes plant for every drop they cover, ordered by the nectar you need. Add drops to choose and rank them."
    const move = (i, step, name, arrow, blocked) => `<button type="button" title="Move ${name}" aria-label="Move ${names[planterDropOrder[i]]} ${name}" onclick="movePlanterDrop(${i}, ${step})" ${blocked ? "disabled" : ""}>${arrow}</button>`
    document.getElementById("planter-drop-ranking").innerHTML = planterDropOrder.map((id, i) => `<li>
        ${planterDropIcons[id] ? planterPicture(planterDropIcons[id]) : ""}
        <span>${names[id]}</span>
        ${move(i, -1, "up", "&#8593;", i === 0)}
        ${move(i, 1, "down", "&#8595;", i === planterDropOrder.length - 1)}
        <button type="button" title="Remove" aria-label="Remove ${names[id]}" onclick="removePlanterDrop(${i})">&times;</button>
    </li>`).join("")
    const left = planterDrops.filter((drop) => !planterDropOrder.includes(drop.id))
    const add = document.getElementById("planter-drop-add")
    setDropdownData("planter-drop-add", left.map((drop) => ({
        label: `${planterDropIcons[drop.id] ? `<img src="./assets/icons/${planterDropIcons[drop.id]}.png" class="icon-img">` : ""}${drop.name}`,
        value: drop.id,
    })))
    const shown = add.querySelector(".value")
    shown.dataset.value = ""
    shown.textContent = "Add a drop"
    add.hidden = !left.length
    updatePlanterCards()
}

async function savePlanterDropOrder(){
    renderPlanterDropRanking()
    const order = [...planterDropOrder]
    const version = planterLoadVersion
    const saved = await saveSettingValue("profile", "planter_drop_order", order)
    if (version !== planterLoadVersion) return
    if (saved) savedPlanterDropOrder = order
    else {
        planterDropOrder = [...savedPlanterDropOrder]
        renderPlanterDropRanking()
    }
}

function addPlanterDrop(id){
    if (!id || !planterDropsReady) return
    planterDropOrder.push(id)
    savePlanterDropOrder()
}

function movePlanterDrop(index, step){
    if (!planterDropsReady) return
    const [id] = planterDropOrder.splice(index, 1)
    planterDropOrder.splice(index + step, 0, id)
    savePlanterDropOrder()
}

function removePlanterDrop(index){
    if (!planterDropsReady) return
    planterDropOrder.splice(index, 1)
    savePlanterDropOrder()
}

async function loadPlanterDropRanking(settings, version){
    const [drops, dropPlanters] = await Promise.all([eel.getPlanterDrops()(), eel.getPlanterDropPlanters()()])
    if (version !== planterLoadVersion) return
    planterDrops = drops
    planterDropPlanters = dropPlanters
    planterDropOrder = Array.isArray(settings.planter_drop_order) ? [...settings.planter_drop_order] : []
    savedPlanterDropOrder = [...planterDropOrder]
    renderPlanterDropRanking()
    updatePlanterDropToggles()
    planterDropsReady = true
}

async function openDropCooldowns(){
    const drops = await eel.getDropCooldowns()()
    const fieldText = names => new Set(names).size === 1 && names.length > 1
        ? `${toTitleCase(names[0])} x${names.length}` : names.map(toTitleCase).join(", ")
    const table = (title, setting) => `<table class="planter-forecast-table drop-cooldowns-table">
        <caption>${title}</caption>
        <tr><th scope="col">Planter</th><th scope="col">Field</th><th scope="col">Drop</th><th scope="col">Days left</th></tr>
        ${drops.filter(drop => drop.setting === setting).map(drop => `<tr>
            <td>${planterName(drop.planter)}</td>
            <td>${fieldText(drop.fields)}</td>
            <td>${drop.drop}</td>
            <td><input type="text" class="poppins-regular textbox" value="${drop.left}" data-drop="${drop.id}" data-days="${drop.days}" data-input-type="float" data-input-limit="6" onfocus="this.select()" onkeypress="return textboxRestriction(this, event)" aria-label="Days left on ${drop.drop} from ${fieldText(drop.fields)}"> of ${drop.days}</td>
        </tr>`).join("")}
    </table>`
    document.getElementById("drop-cooldowns-list").innerHTML =
        table("Monthly Waxes", "planter_monthly_waxes") + table("Bonus Loot", "planter_bonus_loot")
    document.getElementById("drop-cooldowns-error").hidden = true
    document.getElementById("drop-cooldowns-modal").style.display = "flex"
    document.querySelector("#drop-cooldowns-list input").focus()
}

function closeDropCooldowns(){
    document.getElementById("drop-cooldowns-modal").style.display = "none"
}

async function saveDropCooldowns(){
    const error = document.getElementById("drop-cooldowns-error")
    const changed = {}
    let invalid = null
    for (const input of document.querySelectorAll("#drop-cooldowns-list input")){
        const days = Number(input.value)
        const valid = days >= 0 && days <= Number(input.dataset.days)
        input.setAttribute("aria-invalid", !valid)
        if (!valid) invalid ||= input
        //an untouched drop keeps its exact time, which the macro may have just changed
        else if (input.value !== input.defaultValue) changed[input.dataset.drop] = days
    }
    error.hidden = true
    if (invalid){
        error.textContent = `Enter a number from 0 to ${invalid.dataset.days}.`
        error.hidden = false
        invalid.focus()
        return
    }
    try{
        if (Object.keys(changed).length) await eel.setDropCooldowns(changed)()
        closeDropCooldowns()
    }catch(e){
        error.textContent = `The cooldowns weren't saved: ${e?.errorText || e}`
        error.hidden = false
    }
}

let planterLoadVersion = 0
async function loadPlanters({ saveDefaults = true } = {}){
    const version = ++planterLoadVersion
    planterDropsReady = false
    closePresetDialog()
    if (!document.getElementById("planter-grid")) buildPlanterPages()

    const settings = await loadAllSettings()
    if (version !== planterLoadVersion) return
    loadInputs(settings)
    // Missing per-planter field settings default to allowed. Persist them together
    // without holding up the page.
    const missingDefaults = {}
    for (const inp of document.querySelectorAll('input[id^="auto_planter_"][id*="_field_"]')){
        if (!Object.prototype.hasOwnProperty.call(settings, inp.id)){
            inp.checked = true
            missingDefaults[inp.id] = true
        }
    }
    planterPageReady = true
    updatePlanterPage()
    updatePlanterScheduleInputs()
    refreshPlanterForecast()
    loadPlanterDropRanking(settings, version)
    if (saveDefaults && Object.keys(missingDefaults).length){
        eel.saveDictProfileSettings(missingDefaults)().catch(error => console.warn('Could not save planter defaults', error))
    }
    // load auto-planter JSON to set the global gather checkbox
    try{
        const autoData = await eel.getAutoPlanterData()()
        if (version !== planterLoadVersion) return
        if (autoData && typeof autoData.gather !== 'undefined'){
            document.getElementById("auto_planters_gather").checked = !!autoData.gather
        }
    }catch(e){
        console.warn('Failed to load auto-planter data for gather flag', e)
    }
}

async function toggleAutoPlantersGather(val){
    try{
        await eel.setAutoPlanterGather(!!val)()
    }catch(e){
        console.warn('Failed to set auto planter gather flag', e)
    }
}

function clearManualPlantersData(){
    flashButton(document.getElementById("manual-planters-reset-btn"), () => eel.clearManualPlanters())
}

// Clear every auto-planter slot (planter, field and timers)
function resetAutoPlantersTimersAll(){
    flashButton(document.getElementById("auto-planters-reset-btn"), () => eel.resetAutoPlanterTimer('all'))
}

//the nectar order, minimums and fields each preset sets
const planterPresets = (() => {
    const presetMins = {
        auto_priority_0_min: 80,
        auto_priority_1_min: 80,
        auto_priority_2_min: 80,
        auto_priority_3_min: 80,
        auto_priority_4_min: 40,
    };
    const presetFields = {
        auto_field_sunflower: true,
        auto_field_dandelion: true,
        auto_field_mushroom: false,
        auto_field_blue_flower: true,
        auto_field_clover: true,
        auto_field_strawberry: true,
        auto_field_spider: true,
        auto_field_pineapple: true,
        auto_field_stump: false,
        auto_field_cactus: true,
        auto_field_pine_tree: true,
        auto_field_rose: true,
        auto_field_mountain_top: false,
        auto_field_pepper: true,
        auto_field_coconut: false,
    };
    const presetData = {
        blue: {
            auto_priority_0_nectar: "motivating",
            auto_priority_1_nectar: "comforting",
            auto_priority_2_nectar: "satisfying",
            auto_priority_3_nectar: "refreshing",
            auto_priority_4_nectar: "invigorating",
            ...presetMins,
            ...presetFields,
            auto_field_mushroom: true,
            auto_field_bamboo: false,
            auto_field_pumpkin: false,
        },
        red: {
            auto_priority_0_nectar: "invigorating",
            auto_priority_1_nectar: "refreshing",
            auto_priority_2_nectar: "satisfying",
            auto_priority_3_nectar: "motivating",
            auto_priority_4_nectar: "comforting",
            ...presetMins,
            ...presetFields,
            auto_field_bamboo: true,
            auto_field_pumpkin: true,
        },
        white: {
            auto_priority_0_nectar: "satisfying",
            auto_priority_1_nectar: "motivating",
            auto_priority_2_nectar: "refreshing",
            auto_priority_3_nectar: "invigorating",
            auto_priority_4_nectar: "comforting",
            ...presetMins,
            ...presetFields,
            auto_field_bamboo: true,
            auto_field_pumpkin: false,
        },
    };
    return presetData
})()

const presetNectars = (preset) => nectars.map((_, i) => ({
    nectar: planterPresets[preset][`auto_priority_${i}_nectar`],
    min: planterPresets[preset][`auto_priority_${i}_min`],
}))
const samePlanterNectar = (a, b) => a.nectar === b.nectar && a.min === b.min

//how the page's nectars and fields differ from a preset's
function presetChanges(preset){
    const now = readPlanterNectars()
    return {
        nectars: presetNectars(preset).filter((x, i) => !samePlanterNectar(x, now[i])).length,
        fields: fields.filter((field) => planterChecked(`auto_field_${field}`) !== planterPresets[preset][`auto_field_${field}`]),
    }
}

//say when the settings are no longer the preset's
function showPlanterPreset(){
    const preset = planterValue("auto_preset")
    const note = document.getElementById("auto_preset_note")
    const changes = preset in planterPresets ? presetChanges(preset) : { nectars: 0, fields: [] }
    const count = (number, name) => (number ? `${number} ${name}${number === 1 ? "" : "s"}` : "")
    const parts = [count(changes.nectars, "nectar"), count(changes.fields.length, "field")].filter(Boolean)
    note.hidden = document.getElementById("auto_preset_reset").hidden = !parts.length
    if (!(preset in planterPresets)) return
    const name = planterName(preset)
    note.textContent = `${parts.join(" and ")} ${changes.nectars + changes.fields.length === 1 ? "differs" : "differ"} from ${name}`
    document.getElementById("auto_preset_reset").textContent = `Reset to ${name}`
    document.querySelector("#auto_preset .select-area").firstElementChild.textContent = parts.length ? `${name}, edited` : name
}

//a preset replaces the nectar order, minimums and fields, so show what changes first
async function changePreset(ele){
    const preset = getInputValue(ele.id)
    if (!(preset in planterPresets)){
        showPlanterPreset()
        return saveSetting(ele, "profile")
    }
    const version = planterLoadVersion
    const saved = (await loadSettings()).auto_preset
    if (version !== planterLoadVersion) return //another profile is on the page now
    const changes = presetChanges(preset)
    if (!changes.nectars && !changes.fields.length){
        showPlanterPreset()
        return saveSetting(ele, "profile")
    }
    const name = escapeHtml(planterName(preset))
    const now = readPlanterNectars()
    const nectarRow = (label, order, isChanged) => `<span>${label}</span>${order.map((x, i) =>
        `<div class="${isChanged(x, i) ? "changed" : ""}">${planterPicture(nectarIcons[x.nectar])}<b>${escapeHtml(planterName(x.nectar))}</b><small>${x.min}%</small></div>`).join("")}`
    closePresetDialog()
    document.body.insertAdjacentHTML("beforeend", `<div id="preset-modal" class="modal-overlay">
        <div class="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="preset-title">
            <h3 id="preset-title">${preset === saved ? "Reset" : "Switch"} to the ${name} preset?</h3>
            <p>This replaces your nectar order, minimums and fields.${changes.nectars ? " Outlined nectars change." : ""}</p>
            ${changes.nectars ? `<div class="preset-nectars">
                ${nectarRow("Now", now, () => false)}
                ${nectarRow(name, presetNectars(preset), (x, i) => !samePlanterNectar(x, now[i]))}
            </div>` : ""}
            ${changes.fields.length ? `<div class="preset-fields">${changes.fields.map((field) => `<div>${fieldPicture(field)}<span>${planterName(field)}<small>Turns ${planterPresets[preset][`auto_field_${field}`] ? "on" : "off"}</small></span></div>`).join("")}</div>` : ""}
            <div class="modal-actions">
                <button type="button" class="bar-button">Keep mine</button>
                <button type="button" class="purple-button">${preset === saved ? "Reset" : "Switch"} to ${name}</button>
            </div>
        </div>
    </div>`)
    const modal = document.getElementById("preset-modal")
    const [keep, apply] = modal.querySelectorAll(".modal-actions button")
    const cancel = () => {
        closePresetDialog()
        loadInputs({ auto_preset: saved })
    }
    keep.onclick = cancel
    apply.onclick = () => {
        closePresetDialog()
        savePlanterValues({ auto_preset: preset, ...planterPresets[preset] }, "The preset")
    }
    modal.onkeydown = (event) => {
        if (event.key === "Escape") cancel()
        //Tab stays on the dialog's two buttons
        if (event.key === "Tab"){
            event.preventDefault()
            ;(document.activeElement === keep ? apply : keep).focus()
        }
    }
    apply.focus()
}

function closePresetDialog(){
    document.getElementById("preset-modal")?.remove()
}

$("#planters-placeholder")
.load("../htmlImports/tabs/planters.html", loadPlanters)
.on("change", "input", updatePlanterPage)
.on("click", ".planters-tab-item", (event) => openSplitPage("planters", event.currentTarget)) //navigate between pages
.on("click", "[data-planter-mode]", (event) => {
    const input = document.getElementById("planters_mode")
    if (input.value === event.currentTarget.dataset.planterMode) return
    input.value = event.currentTarget.dataset.planterMode
    changePlanterMode()
})
.on("click", ".planter-cell", (event) => {
    openPlanterCell = event.currentTarget.dataset.cell
    showPlanterCells()
})
.on("click", ".planter-tile-open", (event) => {
    openPlanter = event.currentTarget.closest("[data-planter]").dataset.planter
    showAllowedPlanters()
})
.on("dragstart", ".planter-nectar-handle", (event) => {
    const card = event.currentTarget.closest(".planter-nectar")
    const box = card.getBoundingClientRect()
    event.originalEvent.dataTransfer.effectAllowed = "move"
    event.originalEvent.dataTransfer.setDragImage(card, event.originalEvent.clientX - box.left, event.originalEvent.clientY - box.top)
    setTimeout(() => card.classList.add("dragging"))
})
.on("dragover", ".planter-nectar", (event) => {
    if (!document.querySelector(".planter-nectar.dragging")) return
    event.preventDefault()
    document.querySelectorAll(".planter-nectar").forEach((card) => card.classList.toggle("drop-here", card === event.currentTarget))
})
.on("drop", ".planter-nectar", (event) => {
    const dragged = document.querySelector(".planter-nectar.dragging")
    if (!dragged) return
    event.preventDefault()
    movePlanterNectar(Number(dragged.dataset.nectarIndex), Number(event.currentTarget.dataset.nectarIndex))
})
.on("dragend", ".planter-nectar-handle", () => {
    document.querySelectorAll(".planter-nectar").forEach((card) => card.classList.remove("dragging", "drop-here"))
})
.on("keydown", ".planter-nectar-handle", (event) => {
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key]
    if (!step) return
    event.preventDefault()
    const from = Number(event.currentTarget.closest(".planter-nectar").dataset.nectarIndex)
    movePlanterNectar(from, from + step)
    document.querySelectorAll(".planter-nectar-handle")[from + step]?.focus()
})
.on("click", "#export-planters-button", async (event) => {
    event.preventDefault()

    try{
        const jsonSettings = await eel.exportPlanterSettings()()

        if (jsonSettings){
            const metadata = JSON.parse(jsonSettings).metadata || {}

            if (!(await copyText(jsonSettings))) throw new Error("The clipboard is not available")

            let successMsg = "Planter settings exported and copied to clipboard!"
            if (metadata.macro_version){
                successMsg += `\n\nExport details:\nMacro version: ${metadata.macro_version}`
            }
            if (metadata.export_date){
                successMsg += `\nExported: ${new Date(metadata.export_date).toLocaleString()}`
            }

            alert(successMsg)
        } else {
            alert("Failed to export planter settings.")
        }
    }catch(error){
        console.error("Error exporting planter settings:", error)
        alert("An error occurred while exporting planter settings.")
    }
})
.on("click", "#import-planters-button", (event) => {
    event.preventDefault()

    const modal = document.getElementById("import-planters-modal")
    const textarea = document.getElementById("import-planters-json-textarea")
    textarea.value = ""
    modal.style.display = "flex"
})
.on("click", "#cancel-import-planters-button", (event) => {
    event.preventDefault()
    document.getElementById("import-planters-modal").style.display = "none"
})
.on("click", "#confirm-import-planters-button", async (event) => {
    event.preventDefault()

    const textarea = document.getElementById("import-planters-json-textarea")
    const jsonSettings = textarea.value.trim()

    if (!jsonSettings){
        alert("Please paste JSON settings to import.")
        return
    }

    try{
        const result = await eel.importPlanterSettings(jsonSettings)()

        if (result && result.success){
            await loadPlanters()
            document.getElementById("import-planters-modal").style.display = "none"

            let successMsg = "Successfully imported planter settings!"
            if (result.macro_version && result.macro_version !== "unknown"){
                successMsg += `\n\nMacro version: ${result.macro_version}`
            }
            if (typeof result.imported_settings_count !== "undefined"){
                successMsg += `\nImported settings: ${result.imported_settings_count}`
            }

            alert(successMsg)
        } else {
            alert("Failed to import planter settings. Please check your JSON format.")
        }
    }catch(error){
        console.error("Error importing planter settings:", error)
        alert("An error occurred while importing planter settings. Please check your JSON format.")
    }
})
.on("click", "#import-planters-modal", function(event) {
    if (event.target === this){
        $(this).hide()
    }
})
