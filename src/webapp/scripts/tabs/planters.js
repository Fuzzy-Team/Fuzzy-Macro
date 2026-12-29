//when the planter slider changes
function changePlanterMode(save = true){
    const ele = document.getElementById("planters_mode")
    if (save) saveSetting(ele, 'profile')
    const planterMode = {
        0: "off",
        1: "manual",
        2: "auto"
    }
    Array.from(document.getElementsByClassName("planter-tab")).forEach(x => x.style.display="none")
    
    document.getElementById(`planters-${planterMode[ele.value]}`).style.display = "block"
    document.getElementById("planters-plan").style.display = ele.value == 0 ? "none" : "block"
    refreshPlanterForecast()
}

const planters = Object.keys(planterIcons)
const planterArray = toImgArray(planterIcons)
const fields = Object.keys(fieldNectarIcons)
const fieldNectarArray = toImgArray(fieldNectarIcons, true)
const nectars = Object.keys(nectarIcons)
const nectarArray = toImgArray(nectarIcons)

function planterDropDownHTML(id, data, triggerFunction = "saveSetting(this, 'profile')"){
    return buildInput(id,{
        name: "dropdown",
        data,
        triggerFunction,
        length: 11.5
    })
}

function planterHotbarSlotHTML(settingId, domId){
    let options = `<option value="0">0 - Inventory</option>`
    for (let slot = 1; slot <= 7; slot++){
        options += `<option value="${slot}">${slot}</option>`
    }
    return `
        <select id="${domId}" data-setting-id="${settingId}" class="poppins-regular planter-hotbar-slot-select" onchange="savePlanterHotbarSlot(this)">
            ${options}
        </select>
    `
}

function planterIconHTML(planter){
    const icon = planterIcons[planter]
    const name = toTitleCase(planter.replaceAll("_"," "))
    return icon ? `<img src="./assets/icons/${icon}.png" alt="${name}">` : ""
}

function canonicalPlanterKey(planter){
    return String(planter || "").replaceAll(" ", "_")
}

function planterHotbarTileHTML(planter, prefix){
    const settingId = `planter_hotbar_${planter}_slot`
    const domId = `${prefix}_${settingId}`
    const name = toTitleCase(planter.replaceAll("_"," "))
    return `
        <div class="planter-hotbar-tile">
            <div class="planter-hotbar-planter">
                ${planterIconHTML(planter)}
                <span>${name}</span>
            </div>
            ${planterHotbarSlotHTML(settingId, domId)}
        </div>
    `
}

function loadSelectedPlanterHotbarSlots(containerId, enabledPlanters){
    const container = document.getElementById(containerId)
    if (!container) return
    if (!enabledPlanters.length){
        container.innerHTML = `<p class="planter-hotbar-empty">No planters selected.</p>`
        return
    }
    container.innerHTML = enabledPlanters.map(planter => planterHotbarTileHTML(planter, containerId)).join("")
}

function getManualSelectedPlanters(settings){
    const enabled = []
    for (let cycle = 1; cycle <= 5; cycle++){
        for (let slot = 1; slot <= 3; slot++){
            const planter = settings[`cycle${cycle}_${slot}_planter`]
            const planterKey = canonicalPlanterKey(planter)
            if (planterKey && planterKey !== "none" && !enabled.includes(planterKey)){
                enabled.push(planterKey)
            }
        }
    }
    return enabled
}

function getAutoEnabledPlanters(settings){
    return planters.filter(planter => {
        if (planter === "none") return false
        return !!settings[`auto_planter_${planter}`]
    })
}

function loadPlanterHotbarSections(settings){
    loadSelectedPlanterHotbarSlots("manual-selected-planter-hotbar-slots", getManualSelectedPlanters(settings))
    loadSelectedPlanterHotbarSlots("auto-selected-planter-hotbar-slots", getAutoEnabledPlanters(settings))
}

async function savePlanterSettingAndRefresh(ele){
    await saveSetting(ele, 'profile')
    const settings = await loadAllSettings()
    loadPlanterHotbarSections(settings)
    loadInputsWithDuplicateSelects(settings)
}

async function saveAutoPlanterEnabledAndRefresh(ele){
    await saveSetting(ele, 'profile')
    updatePlanterRestrictionSummaries()
    const settings = await loadAllSettings()
    loadPlanterHotbarSections(settings)
    loadInputsWithDuplicateSelects(settings)
    updatePlanterDropToggles(settings)
}

async function savePlanterHotbarSlot(ele){
    const id = ele.dataset.settingId
    await saveSetting(ele, 'profile')
    const matchingSelects = document.querySelectorAll(`select[data-setting-id="${id}"]`)
    matchingSelects.forEach(select => {
        if (select !== ele) select.value = ele.value
    })
}

function refreshPlanterHotbarSlotSelects(settings){
    Object.entries(settings).forEach(([key, value]) => {
        if (!key.startsWith("planter_hotbar_") || !key.endsWith("_slot")) return
        document.querySelectorAll(`select[data-setting-id="${key}"]`).forEach(select => {
            select.value = value
        })
    })
}

//a planter drop can only be turned on while one of the planters it uses is selected
async function updatePlanterDropToggles(settings, version = planterLoadVersion){
    const dropPlanters = await eel.getPlanterDropPlanters()()
    if (version !== planterLoadVersion) return
    Object.entries(dropPlanters).forEach(([settingId, names]) => {
        const box = document.querySelector(`input[data-setting-id="${settingId}"]`)
        const hint = document.getElementById(`${box.id}_hint`)
        const unavailable = !names.some(name => settings[`auto_planter_${name}`]) && !box.checked
        box.disabled = unavailable
        hint.style.display = unavailable ? "" : "none"
    })
}

async function savePlanterDropSetting(ele){
    await saveSetting(ele, 'profile')
    updatePlanterDropToggles(await loadAllSettings())
}

async function savePlanterPlanSetting(ele){
    await saveSetting(ele, 'profile')
    updatePlanterScheduleInputs()
    refreshPlanterForecast()
}

//show only the input the slot's schedule uses
function updatePlanterScheduleInputs(){
    for (let slot = 1; slot <= 3; slot++){
        const kind = document.getElementById(`planter_slot${slot}_schedule`).value
        document.getElementById(`planter_slot${slot}_hours`).hidden = kind !== "timer"
        document.getElementById(`planter_slot${slot}_times`).hidden = kind !== "clock"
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

async function refreshPlanterForecast(){
    const box = document.getElementById("planter-forecast")
    if (!box || document.getElementById("planters_mode").value == 0) return
    const data = await eel.getPlanterForecast()()
    if (!data){
        box.innerHTML = "<p>No nectar reading yet. The macro takes one while it runs planters.</p>"
        return
    }
    const title = text => text.replace(/_/g, " ").replace(/\b\w/g, letter => letter.toUpperCase())
    const heads = data.steps.map(step =>
        `<th scope="col">After ${title(step.planter)}<small>${title(step.field)}<br>${formatForecastTime(step.seconds)}</small></th>`).join("")
    const rows = Object.keys(data.now).map(nectar => `<tr>
        <th scope="row">${nectarArray[nectars.indexOf(nectar)] || title(nectar)}</th>
        <td>${Math.round(data.now[nectar])}%</td>
        ${data.steps.map(step => `<td>${Math.round(step.nectar[nectar])}%</td>`).join("")}
    </tr>`).join("")
    const minutesAgo = Math.floor(data.readAgo / 60)
    box.innerHTML = `<table class="planter-forecast-table">
            <tr><th></th><th scope="col">Now</th>${heads}</tr>${rows}
        </table>
        <p>Estimated from the nectar the macro read ${minutesAgo < 1 ? "just now" : `${minutesAgo} min ago`}. It assumes each planter is harvested on time.</p>`
}
setInterval(() => {
    if (document.getElementById("planter-forecast")?.offsetParent) refreshPlanterForecast()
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
    document.getElementById("planter-drop-ranking").innerHTML = planterDropOrder.map((id, i) => `<li>
        <span>${names[id]}</span>
        <button type="button" aria-label="Move ${names[id]} up" onclick="movePlanterDrop(${i}, -1)" ${i ? "" : "disabled"}>&#8593;</button>
        <button type="button" aria-label="Move ${names[id]} down" onclick="movePlanterDrop(${i}, 1)" ${i < planterDropOrder.length - 1 ? "" : "disabled"}>&#8595;</button>
        <button type="button" aria-label="Remove ${names[id]}" onclick="removePlanterDrop(${i})">Remove</button>
    </li>`).join("")
    document.getElementById("planter-drop-add").innerHTML = `<option value="">Add a drop</option>` + planterDrops
        .filter(drop => !planterDropOrder.includes(drop.id))
        .map(drop => `<option value="${drop.id}">${drop.name}</option>`).join("")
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
    const drops = await eel.getPlanterDrops()()
    if (version !== planterLoadVersion) return
    planterDrops = drops
    planterDropOrder = Array.isArray(settings.planter_drop_order) ? [...settings.planter_drop_order] : []
    savedPlanterDropOrder = [...planterDropOrder]
    renderPlanterDropRanking()
    planterDropsReady = true
}

async function openDropCooldowns(){
    const drops = await eel.getDropCooldowns()()
    const planterName = planter => planterArray[planters.indexOf(planter)]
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

function loadInputsWithDuplicateSelects(settings){
    loadInputs(settings)
    refreshPlanterHotbarSlotSelects(settings)
}


function planterCycleRowHTML(cellHTML){
    return [1, 2, 3].map(slot => `<td>${cellHTML(slot)}</td>`).join("")
}

function planterCycleCheckboxHTML(id, marginTop){
    return `<label class="checkbox-container" style="margin-top:${marginTop}">
                    <input type="checkbox" id = "${id}" onchange="saveSetting(this, 'profile')">
                    <span class="checkmark"></span>
                </label>`
}

let planterLoadVersion = 0
async function loadPlanters({ saveDefaults = true } = {}){
    const version = ++planterLoadVersion
    planterDropsReady = false
    const cycleElement = document.getElementById("manual-planters-cycles")
    const cycleParts = [`
            <h2>Planter Cycles</h2>
            <p style = "font-weight:500; font-size:1rem;">The macro can place and collect up to 3 planters at once each cycle. Setting a field or planter as 'none' will make the macro ignore that slot</p>
        `]
    for (let i=1; i < 6;i++){
        cycleParts.push(`
        <div class="seperator" style="margin-bottom: 1rem;"></div>
        <h3 class="poppins-semibold">Cycle ${i}</h3>
        <table style="margin-top: 1rem; row-gap: 1rem;">
            <tr>
                <td><h4 class="poppins-regular">Planters:</h4></td>
                ${planterCycleRowHTML(slot => planterDropDownHTML(`cycle${i}_${slot}_planter`, planterArray, "savePlanterSettingAndRefresh(this)"))}
            </tr>
            <tr>
                <td><h4 class="poppins-regular">Fields:</h4></td>
                ${planterCycleRowHTML(slot => planterDropDownHTML(`cycle${i}_${slot}_field`, fieldNectarArray))}
            </tr>
            <tr>
                <td>
                    <h4 class="poppins-regular">Gather in Planter Field:</h4>
                    <div class="poppins-regular" style="font-size:0.9rem; color: #adb4bc">The field's gather settings match <br>those in the gather tab</div>
                </td>
                
                ${planterCycleRowHTML(slot => planterCycleCheckboxHTML(`cycle${i}_${slot}_gather`, "-0.6rem"))}
            </tr>
            <tr>
                <td>
                    <h4 class="poppins-regular">Glitter:</h4>
                    <div class="poppins-regular" style="font-size:0.9rem; color: #adb4bc">Use Glitter when placing a planter. <br>Speeds up planter growth by 25%</div>
                </td>
                ${planterCycleRowHTML(slot => planterCycleCheckboxHTML(`cycle${i}_${slot}_glitter`, "-1.2rem"))}
            </tr>
        </table>
        `)
    }
    cycleElement.innerHTML = cycleParts.join("")

    const nectarPriorityElement = document.getElementById("auto-nectar-priority")
    const nectarParts = []
    for(let i = 0; i < nectars.length; i++){
        nectarParts.push(`
        <form style="display: flex; align-items:flex-start; justify-content: space-between; padding-right: 5%; margin-top:1rem" ;="">
            ${planterDropDownHTML(`auto_priority_${i}_nectar`, nectarArray)}
            <input type="text" id="auto_priority_${i}_min" style="width: 10rem; margin-top: 0.6rem;" class="poppins-regular textbox" data-input-type="int" data-input-limit="3" onkeypress="return textboxRestriction(this, event)" onchange="saveSetting(this, 'profile')">
        </form>
        `)
    }
    nectarPriorityElement.innerHTML = nectarParts.join("")

    // Note: Each planter panel embeds its enable checkbox
    const planterFieldRestrictionsElement = document.getElementById("auto-planter-field-restrictions")
    const restrictionParts = []
    // For each planter, create a collapsible section that shows allowed fields when expanded
    for(let i = 0; i < planters.length; i++){
        if (planters[i] == "none") continue
        const fieldParts = []
        for(let j = 0; j < fields.length; j++){
            if (fields[j] == "none") continue
            const fieldId = `auto_planter_${planters[i]}_field_${fields[j]}`
            fieldParts.push(`
                <div style="display:flex; align-items:center; gap:0.4rem; width: 220px;">
                    <label style="white-space:nowrap; flex:1">${fieldNectarArray[j]}</label>
                    <label class="checkbox-container" style="margin-top: 0;">
                        <input type="checkbox" id="${fieldId}" onchange="saveSetting(this, 'profile'); updatePlanterRestrictionSummaries()">
                        <span class="checkmark"></span>
                    </label>
                </div>
            `)
        }
        const summaryId = `planter_restriction_summary_${planters[i]}`
        const enableId = `auto_planter_${planters[i]}`
        restrictionParts.push(`
        <details style="margin-top:0.6rem; transition: box-shadow 0.15s;">
            <summary title="Click to expand and view allowed fields" style="display:flex; align-items:center; justify-content:space-between; cursor:pointer;">
                <div style="display:flex; align-items:center; gap:0.6rem;">
                    <label class="checkbox-container" style="margin:0;">
                        <input type="checkbox" id="${enableId}" onchange="saveAutoPlanterEnabledAndRefresh(this)">
                        <span class="checkmark"></span>
                    </label>
                    <div>${planterArray[i]}</div>
                </div>
                <div style="font-size:0.9rem; color:#6b7280" id="${summaryId}">Allowed fields: 0</div>
            </summary>
            <div style="display:flex; flex-wrap:wrap; gap:0.6rem; padding-top:0.8rem;">
                ${fieldParts.join("")}
            </div>
        </details>
        `)
    }
    planterFieldRestrictionsElement.innerHTML = restrictionParts.join("")

    const allowedFieldsElement = document.getElementById("auto-allowed-fields")
    const allowedFieldParts = []
    for(let i = 0; i < fields.length; i++){
        if (fields[i] == "none") continue
        allowedFieldParts.push(`
        <form style="display: flex; align-items:flex-start; justify-content: space-between; padding-right: 10%; margin-top:1rem" ;="">
            <div style="width: 70%;">
                <label>${fieldNectarArray[i]}</label>
            </div>
            <label class="checkbox-container" style="margin-top: 0.6rem;">
                    <input type="checkbox" id="auto_field_${fields[i]}" onchange="saveSetting(this, 'profile')">
                    <span class="checkmark"></span>
                </label>
        </form>
        `)
    }
    allowedFieldsElement.innerHTML = allowedFieldParts.join("")

    const settings = await loadAllSettings()
    if (version !== planterLoadVersion) return
    loadPlanterHotbarSections(settings)
    loadInputsWithDuplicateSelects(settings)
    updatePlanterDropToggles(settings)
    updatePlanterScheduleInputs()
    loadPlanterDropRanking(settings, version)
    // Missing per-planter field settings default to allowed. Persist them together
    // without holding up the panel or retaining detached checkboxes across an await.
    const missingDefaults = {}
    for (const inp of document.querySelectorAll('input[id^="auto_planter_"][id*="_field_"]')){
        if (!Object.prototype.hasOwnProperty.call(settings, inp.id)){
            inp.checked = true
            missingDefaults[inp.id] = true
        }
    }
    updatePlanterRestrictionSummaries()
    if (saveDefaults && Object.keys(missingDefaults).length){
        eel.saveDictProfileSettings(missingDefaults)().catch(error => console.warn('Could not save planter defaults', error))
    }
    // load auto-planter JSON to set the global gather checkbox
    try{
        const autoData = await eel.getAutoPlanterData()()
        if (version !== planterLoadVersion) return
        const gatherCheckbox = document.getElementById("auto_planters_gather")
        if (gatherCheckbox && autoData && typeof autoData.gather !== 'undefined'){
            gatherCheckbox.checked = !!autoData.gather
        }
    }catch(e){
        console.warn('Failed to load auto-planter data for gather flag', e)
    }
    if (version === planterLoadVersion) changePlanterMode(false)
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

// Update the displayed "Allowed fields: X" summary for each planter
function updatePlanterRestrictionSummaries(){
    for(let i = 0; i < planters.length; i++){
        if (planters[i] == "none") continue
        const inputs = document.querySelectorAll(`input[id^="auto_planter_${planters[i]}_field_"]`)
        let count = 0
        for (let j = 0; j < inputs.length; j++){
            if (inputs[j].checked) count++
        }
        const summary = document.getElementById(`planter_restriction_summary_${planters[i]}`)
        if (summary) summary.innerText = `Allowed fields: ${count}`
        // Update visual style for enabled state
        togglePlanterEnabledStyle(planters[i])
    }
}

// Toggle visual highlight for a planter panel when globally enabled
function togglePlanterEnabledStyle(planterName){
    const summaryId = `planter_restriction_summary_${planterName}`
    const enableCheckbox = document.getElementById(`auto_planter_${planterName}`)
    const summaryElem = document.getElementById(summaryId)
    if (!summaryElem) return
    const detailsElem = summaryElem.closest('details')
    if (!detailsElem) return
    if (enableCheckbox && enableCheckbox.checked){
        detailsElem.style.boxShadow = '0 0 0 2px rgba(96,165,250,0.12)'
        detailsElem.style.borderRadius = '6px'
        detailsElem.style.border = '1px solid rgba(96,165,250,0.25)'
    } else {
        detailsElem.style.boxShadow = ''
        detailsElem.style.border = 'none'
    }
}

function changePreset(ele){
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
    saveSetting(ele, "profile")
    const preset = getInputValue(ele.id)
    if (preset in presetData){
        const data = presetData[preset]
        loadInputs(data, save="profile")
    }
}

$("#planters-placeholder")
.load("../htmlImports/tabs/planters.html", loadPlanters)
.on("click", "#export-planters-button", async (event) => {
    event.preventDefault()

    try{
        const jsonSettings = await eel.exportPlanterSettings()()

        if (jsonSettings){
            const metadata = JSON.parse(jsonSettings).metadata || {}

            await navigator.clipboard.writeText(jsonSettings)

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
