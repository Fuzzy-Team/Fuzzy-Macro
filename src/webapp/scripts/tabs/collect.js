/*
=============================================
Collect Tab
=============================================
*/


// a task's row: its picture, name, description and on/off switch. Tasks with settings of their own get a heading.
function collectTaskHTML({ id, title, desc, type }, heading) {
    const key = { ant_challenge: id, sprouts_enable: "collect_sprouts", sticker_sprout_watch: "collect_sticker_sprout" }[id]
        || (id.endsWith("_badge") ? `badge_${id.replace("_badge", "")}` : `collect_${id}`)
    return `
        <form class="${heading ? "task-heading" : "task-tile"}" title="${stripHTMLTags(desc)}" onsubmit="return false">
            ${itemIcon(TASK_ICONS, key, title)}
            <div class="task-text">
                ${heading ? `<h2 id="${heading.toLowerCase().replaceAll(" ", "-")}">${heading}</h2>` : ""}
                <label for="${id}">${title}</label>
                <p>${desc}</p>
            </div>
            <label class="checkbox-container switch">
                <input type="checkbox" role="switch" id="${id}" aria-label="${heading || title}" onchange="${type.triggerFunction}">
                <span class="checkmark"></span>
            </label>
        </form>`
}

// tasks that are only on or off, side by side, then any settings they share
function buildCollectTiles(parent, title, desc, tasks, settings = [], className = "") {
    buildStandardContainer(parent, title, desc, settings)
    parent.lastElementChild.querySelector(".seperator")
        .insertAdjacentHTML("afterend", `<div class="task-tiles ${className}">${tasks.map((task) => collectTaskHTML(task)).join("")}</div>`)
}

// one task with its settings below it
function buildCollectTask(parent, name, task, settings) {
    buildStandardContainer(parent, name, "", settings)
    parent.lastElementChild.querySelector("h2").outerHTML = collectTaskHTML(task, name)
}

// the page cards' counts, which pictures are dimmed, and the open reward popup's count
function refreshCollect() {
    document.querySelectorAll(".collect-tab-item").forEach((card) => {
        const switches = Array.from(document.querySelectorAll(`#${card.id}-tab input[role="switch"]`))
        const on = switches.filter((input) => input.checked).length
        const state = switches.length === 1 ? (on ? "On" : "Off") : `${on} of ${switches.length} on`
        switches.forEach((input) => input.closest("form").classList.toggle("off", !input.checked))
        card.querySelector("small").textContent = state
        card.title = `${card.querySelector(".tab-name").textContent} (${state})`
        card.setAttribute("aria-label", card.title)
    })
    refreshRewardPicker()
}

function openCollectPage(card) {
    switchSubtab("collect", card)
    document.querySelectorAll(".collect-tab-item").forEach((x) => x.setAttribute("aria-current", String(x === card)))
    const settings = document.querySelector(`#${card.id}-tab .split-settings`)
    settings.scrollTo(0, 0)
    settings.dataset.jumped = ""
    updateSections(settings)
}

// Memory Match reward lists: every list is in the popup, and only the one being chosen is shown
let rewardOpener = null

function openRewardList() {
    return document.querySelector("#memory-match-reward-modal .multi-checklist:not([hidden])")
}

function openRewardPicker(id, opener) {
    const { title, desc } = memoryMatchRewardLists.find((list) => list.id === id)
    const modal = document.getElementById("memory-match-reward-modal")
    modal.querySelectorAll(".multi-checklist").forEach((list) => (list.hidden = list.id !== id))
    document.getElementById("memory-match-reward-title").textContent = title
    document.getElementById("memory-match-reward-desc").textContent = desc
    // a board's list starts with every reward allowed, so there the useful reset is turning them all on
    document.getElementById("reset-memory-match-rewards").textContent = openRewardList().dataset.inverted ? "Allow All" : "Clear"
    const search = document.getElementById("memory-match-reward-search")
    search.value = ""
    refreshRewardPicker()
    modal.style.display = "flex"
    openRewardList().scrollTop = 0
    rewardOpener = opener
    search.focus()
}

function closeRewardPicker() {
    document.getElementById("memory-match-reward-modal").style.display = "none"
    rewardOpener?.focus()
}

function refreshRewardPicker() {
    const list = openRewardList()
    if (!list) return
    const words = document.getElementById("memory-match-reward-search").value.toLowerCase().split(/\s+/).filter(Boolean)
    const options = Array.from(list.children)
    options.forEach((option) => {
        const name = option.querySelector(".multi-check-label").textContent.toLowerCase()
        option.hidden = !words.every((word) => name.includes(word))
    })
    const chosen = list.querySelectorAll("input:checked").length
    document.getElementById("memory-match-reward-count").textContent = `${chosen} of ${options.length} ${list.dataset.inverted ? "allowed" : "chosen"}`
    document.getElementById("memory-match-reward-none").hidden = options.some((option) => !option.hidden)
}

async function resetRewards() {
    const list = openRewardList()
    list.querySelectorAll("input").forEach((input) => (input.checked = !!list.dataset.inverted))
    await saveSetting(list, "profile")
    refreshCollect()
}

function clearBlenderData(ele){
    flashButton(ele, () => eel.clearBlender())
}

// the - / + buttons beside a blender number box
function stepBlenderInput(id, delta, min){
    const box = document.getElementById(id)
    box.value = Math.max(min, (parseInt(box.value, 10) || 0) + delta)
    box.dispatchEvent(new Event("change"))
}

const BLENDER_SLOT_KEYS = ["item", "quantity", "quantity_max", "repeat", "repeat_inf"]
const BLENDER_SLOT_DEFAULT = ["none", 1, false, 1, false]
const BLENDER_MAX_SLOTS = 20 // BLENDER_ITEM_SLOTS in settings_defaults.py

function readBlenderSlot(slot){
    return BLENDER_SLOT_KEYS.map((key) => getInputValue(`blender_${key}_${slot.dataset.slot}`))
}

// rows[i] are the values for slot i + 1. Saved along with how many slots are in use.
// order, when slots moved, is each new position's old slot number (see moveBlenderSlots in gui.py).
function saveBlenderSlots(rows, count, order){
    const next = { blender_slots: count }
    rows.forEach((row, i) => BLENDER_SLOT_KEYS.forEach((key, j) => next[`blender_${key}_${i + 1}`] = row[j]))
    loadInputs(next, "profile")
    if (order) eel.moveBlenderSlots(order)
}

// numbers, screen reader labels, and the limits on removing and adding
function refreshBlenderSlots(){
    const slots = document.querySelectorAll(".blender-slot")
    slots.forEach((slot, i) => {
        const [amount, repeat] = slot.querySelectorAll(".textbox")
        slot.querySelector(".blender-slot-num").textContent = i + 1
        slot.querySelector(".blender-slot-num").setAttribute("aria-label", `Move slot ${i + 1}`)
        amount.setAttribute("aria-label", `Slot ${i + 1} amount`)
        repeat.setAttribute("aria-label", `Slot ${i + 1} repeat count`)
        const remove = slot.querySelector(".blender-slot-remove")
        remove.setAttribute("aria-label", `Remove slot ${i + 1}`)
        remove.disabled = slots.length === 1
    })
    document.querySelector(".blender-add").disabled = slots.length >= BLENDER_MAX_SLOTS
}

function setBlenderSlots(count){
    document.querySelector(".blender-queue").innerHTML = Array.from({ length: count }, (_, i) => blenderSlotHTML(i + 1)).join("")
    refreshBlenderSlots()
}

function addBlenderSlot(){
    const queue = document.querySelector(".blender-queue")
    const rows = Array.from(queue.children).map(readBlenderSlot)
    if (rows.length >= BLENDER_MAX_SLOTS) return
    rows.push(BLENDER_SLOT_DEFAULT)
    queue.insertAdjacentHTML("beforeend", blenderSlotHTML(rows.length))
    refreshBlenderSlots()
    queue.lastElementChild.scrollIntoView({ block: "nearest" })
    saveBlenderSlots(rows, rows.length)
}

function removeBlenderSlot(button){
    const slots = Array.from(document.querySelectorAll(".blender-slot"))
    const rows = slots.map(readBlenderSlot)
    rows.splice(slots.indexOf(button.closest(".blender-slot")), 1)
    rows.push(BLENDER_SLOT_DEFAULT) // the freed last slot goes back to its defaults
    const order = slots.map((slot) => Number(slot.dataset.slot)).filter((n) => n !== Number(button.closest(".blender-slot").dataset.slot))
    slots.pop().remove()
    refreshBlenderSlots()
    saveBlenderSlots(rows, slots.length, order)
}

// Slots are dragged around in the page, but each keeps its own setting ids. Once the order
// is final, put the cards back and write each slot's settings into its new position.
function commitBlenderOrder(save){
    const queue = document.querySelector(".blender-queue")
    const slots = Array.from(queue.children)
    const rows = slots.map(readBlenderSlot)
    const order = slots.map((slot) => Number(slot.dataset.slot))
    slots.sort((a, b) => a.dataset.slot - b.dataset.slot).forEach((slot) => queue.appendChild(slot))
    refreshBlenderSlots()
    if (save) saveBlenderSlots(rows, rows.length, order)
}

// sprout drops that aren't ability tokens, most wanted first
const sproutLootTokens = [
    "Festive Blessing Token",
    "Beesmas Cheer Token",
    "Treat",
    "Sunflower Seed",
    "Pineapple",
    "Strawberry",
    "Blueberry",
    "Jelly Bean",
    "Snowflake",
    "Coconut",
    "Honey Token",
]

const sproutAIFieldTokens = {
    sunflower: ["Sunflower Seed"],
    pineapple: ["Pineapple"],
    strawberry: ["Strawberry"],
    coconut: ["Coconut"],
    "blue flower": ["Blueberry"],
    bamboo: ["Blueberry"],
    "pine tree": ["Blueberry"],
    stump: ["Blueberry"],
    mushroom: ["Strawberry"],
    rose: ["Strawberry"],
    pepper: ["Strawberry"],
}

function parseSproutAITokenList(value) {
    if (!value) return []
    return value.split(",").map((token) => token.trim()).filter(Boolean)
}

function getSproutAITokenState() {
    const tokenNames = fuzzyAITokenNames.filter((token) => !NOT_TOKENS.includes(token))
    const preferred = parseSproutAITokenList(document.getElementById("sprouts_preferred_tokens")?.value || "")
    const ignored = new Set(parseSproutAITokenList(document.getElementById("sprouts_ignored_tokens")?.value || ""))
    const ordered = []
    preferred.forEach((token) => {
        if (tokenNames.includes(token) && !ordered.includes(token)) ordered.push(token)
    })
    tokenNames.forEach((token) => {
        if (!ordered.includes(token)) ordered.push(token)
    })
    return ordered.map((token) => ({
        name: token,
        enabled: !ignored.has(token),
    }))
}

let sproutAITokenSeq = 0
let sproutAITokenOwner = null
let sproutAITokenPresetPending = false

// Save and the hive colours wait while a preset is still being built
function setSproutAITokenBusy(busy) {
    const list = document.getElementById("sprout-ai-token-list")
    if (list) list.inert = sproutAITokenPresetPending
    document
        .querySelectorAll("#save-sprout-ai-tokens-button, #sprout-ai-token-modal .token-colors button")
        .forEach((button) => (button.disabled = busy))
}

async function renderSproutAITokenList(color, isStale) {
    const container = document.getElementById("sprout-ai-token-list")
    if (!container) return false
    return await renderTokenRows(container, "sprout", getSproutAITokenState(), TOKEN_GROUPS, color, isStale)
}

function refreshSproutAITokenRows() {
    updateTokenList(document.getElementById("sprout-ai-token-list"))
}

// the element a dragged row should go in front of, or null to go last
function getDragAfterRowElement(container, y, rowSelector) {
    const rows = Array.from(container.querySelectorAll(rowSelector))
    return rows.reduce((closest, row) => {
        const box = row.getBoundingClientRect()
        const offset = y - box.top - box.height / 2
        if (offset < 0 && offset > closest.offset) return { offset, element: row }
        return closest
    }, { offset: Number.NEGATIVE_INFINITY, element: null }).element
}

async function applySproutAITokenPreset(presetName) {
    const list = document.getElementById("sprout-ai-token-list")
    if (!list) return
    const seq = ++sproutAITokenSeq
    sproutAITokenPresetPending = true
    setSproutAITokenBusy(true)
    try {
        const allTokenNames = fuzzyAITokenNames
        const tokenNames = allTokenNames.filter((token) => !NOT_TOKENS.includes(token))
        const color = list.dataset.hive || "all"
        let preferred = []
        // duped tokens stay listed but start off
        let singles = tokenNames.filter((token) => !token.startsWith("Duped "))
        if (presetName === "loot" || presetName === "all") {
            // the field's own drop leads, since its sprouts spawn the most of it
            const fieldDropdown = document.getElementById("sprouts_field")
            const field = fieldDropdown ? getDropdownValue(fieldDropdown) : "sunflower"
            preferred = [...(sproutAIFieldTokens[field] || []), ...sproutLootTokens]
            if (presetName === "all") {
                const [ranking, tokenHives] = await Promise.all([
                    eel.loadFuzzyAITokenRanking(field, color)(),
                    HIVE_NAMES[color] ? eel.getTokenHiveColors()() : Promise.resolve(null),
                ])
                if (seq !== sproutAITokenSeq) return
                if (tokenHives) {
                    singles = singles.filter((token) => tokenHiveList(token, tokenHives).includes(color))
                }
                // abilities follow the loot, in the picked hive colour's order
                preferred.push("Token Link", ...parseSproutAITokenList(ranking?.preferred_tokens), ...singles)
            }
            preferred = preferred.filter((token) => singles.includes(token))
        }
        preferred = preferred.filter((token, index, arr) => arr.indexOf(token) === index)
        const ignored = allTokenNames.filter((token) => NOT_TOKENS.includes(token) || !preferred.includes(token))
        document.getElementById("sprouts_preferred_tokens").value = preferred.join(",")
        document.getElementById("sprouts_ignored_tokens").value = ignored.join(",")
        await renderSproutAITokenList(color, () => seq !== sproutAITokenSeq)
    } catch (error) {
        if (seq !== sproutAITokenSeq) return
        console.error("Failed to load sprout token preset:", error)
        alert("Could not apply the token preset. Please select the preset again.")
    } finally {
        if (seq === sproutAITokenSeq) {
            sproutAITokenPresetPending = false
            setSproutAITokenBusy(false)
        }
    }
}

async function saveSproutAITokenPopup() {
    const list = document.getElementById("sprout-ai-token-list")
    if (!list || !sproutAITokenOwner?.ready || sproutAITokenPresetPending) return
    const preferred = []
    const ignored = fuzzyAITokenNames.filter((token) => NOT_TOKENS.includes(token))
    const tokens = readTokenRows(list)
    const snapshot = JSON.stringify(tokens)
    tokens.forEach((token) => {
        if (token.enabled) preferred.push(token.name)
        else if (!ignored.includes(token.name)) ignored.push(token.name)
    })
    // read now, so a colour clicked and cancelled while the lists save isn't kept
    const color = list.dataset.hive || "all"
    const preferredInput = document.getElementById("sprouts_preferred_tokens")
    const ignoredInput = document.getElementById("sprouts_ignored_tokens")
    preferredInput.value = preferred.join(",")
    ignoredInput.value = ignored.join(",")
    // Cancel or a preset moves the seq on, and then the popup isn't this save's to close
    const seq = sproutAITokenSeq
    setSproutAITokenBusy(true)
    try {
        await eel.saveDictProfileSettings({
            sprouts_preferred_tokens: preferredInput.value,
            sprouts_ignored_tokens: ignoredInput.value,
            ai_token_hive_color: color,
        }, sproutAITokenOwner.profile)()
    } catch (error) {
        console.error("Failed to save sprout token settings:", error)
        alert(`Token settings were not saved: ${error?.errorText || error}`)
        return
    } finally {
        if (seq === sproutAITokenSeq) setSproutAITokenBusy(false)
    }
    if (seq === sproutAITokenSeq && JSON.stringify(readTokenRows(list)) === snapshot) closeSproutAITokenPopup()
}

async function openSproutAITokenPopup() {
    // Preset buttons write into the hidden token inputs, so load the saved lists
    // again: after Cancel the next open must not show the discarded preset.
    const seq = ++sproutAITokenSeq
    sproutAITokenOwner = {}
    sproutAITokenPresetPending = false
    setSproutAITokenBusy(false)
    try {
        const settings = await loadAITokenSettings(sproutAITokenOwner)
        if (seq !== sproutAITokenSeq) return
        const color = settings.ai_token_hive_color
        const preferredInput = document.getElementById("sprouts_preferred_tokens")
        const ignoredInput = document.getElementById("sprouts_ignored_tokens")
        if (preferredInput && typeof settings.sprouts_preferred_tokens === "string") {
            preferredInput.value = settings.sprouts_preferred_tokens
        }
        if (ignoredInput && typeof settings.sprouts_ignored_tokens === "string") {
            ignoredInput.value = settings.sprouts_ignored_tokens
        }
        const rendered = await renderSproutAITokenList(color, () => seq !== sproutAITokenSeq)
        if (!rendered || seq !== sproutAITokenSeq) return
        sproutAITokenOwner.ready = true
    } catch (error) {
        if (seq !== sproutAITokenSeq) return
        sproutAITokenOwner = null
        console.error("Failed to load sprout token settings:", error)
        alert("Could not load the saved sprout token settings. Please try opening the token list again.")
        return
    }
    const modal = document.getElementById("sprout-ai-token-modal")
    if (modal) modal.style.display = "flex"
}

function closeSproutAITokenPopup() {
    sproutAITokenSeq++
    sproutAITokenOwner = null
    sproutAITokenPresetPending = false
    setSproutAITokenBusy(false)
    hideTokenGroup()
    const modal = document.getElementById("sprout-ai-token-modal")
    if (modal) modal.style.display = "none"
}

async function loadCollect(){
    const settings = await loadAllSettings()
    setBlenderSlots(settings.blender_slots)
    loadInputs(settings)
    openCollectPage(document.getElementById(getActiveSubtab("activeCollectSubtab", "collect-dispensers")))
}

$("#collect-placeholder")
.load("../htmlImports/tabs/collect.html", () => {
    document.querySelectorAll("#collect-placeholder .split-settings").forEach(watchSections)
    // the cards' change events don't bubble
    document.getElementById("memory-match-reward-modal").addEventListener("change", refreshRewardPicker, true)
    return loadCollect()
 })
 .on("click", ".collect-tab-item", (event) => openCollectPage(event.currentTarget))
 .on("change", "input[role=switch]", refreshCollect)
 .on("input", "#memory-match-reward-search", refreshRewardPicker)
 .on("click", "#reset-memory-match-rewards", resetRewards)
 .on("click", "#close-memory-match-rewards", closeRewardPicker)
 .on("keydown", "#memory-match-reward-modal", (event) => {
    if (event.key === "Escape") {
        event.preventDefault()
        closeRewardPicker()
    } else if (event.key === " " && event.target.matches(".multi-check-option input")) {
        toggleMultiCheckOption(event.target.parentElement, event)
    } else if (event.key === "Tab") {
        // stay inside the popup
        const items = Array.from(event.currentTarget.querySelectorAll("input, button")).filter((item) => item.offsetParent)
        const next = items.indexOf(document.activeElement) + (event.shiftKey ? -1 : 1)
        if (next >= 0 && next < items.length) return
        event.preventDefault()
        items[next < 0 ? items.length - 1 : 0].focus()
    }
 })
 .on("click", "#cancel-sprout-ai-tokens-button", closeSproutAITokenPopup)
 .on("click", "#save-sprout-ai-tokens-button", saveSproutAITokenPopup)
 .on("click", ".sprout-ai-token-preset", (event) => {
    event.preventDefault()
    applySproutAITokenPreset(event.currentTarget.dataset.preset)
 })
 .on("click", ".sprout-ai-token-up", (event) => moveTokenRow(event.currentTarget.closest(".sprout-ai-token-row"), -1))
 .on("click", ".sprout-ai-token-down", (event) => moveTokenRow(event.currentTarget.closest(".sprout-ai-token-row"), 1))
 .on("dragstart", ".blender-slot-num", (event) => {
    const slot = event.currentTarget.closest(".blender-slot")
    const box = slot.getBoundingClientRect()
    event.originalEvent.dataTransfer.effectAllowed = "move"
    event.originalEvent.dataTransfer.setDragImage(slot, event.originalEvent.clientX - box.left, event.originalEvent.clientY - box.top)
    setTimeout(() => slot.classList.add("dragging"))
 })
 .on("dragend", ".blender-slot-num", (event) => {
    event.currentTarget.closest(".blender-slot").classList.remove("dragging")
    // dropped outside the list, or Esc: put everything back
    commitBlenderOrder(event.originalEvent.dataTransfer.dropEffect !== "none")
 })
 .on("dragover", ".blender-queue", (event) => {
    event.preventDefault()
    const dragging = document.querySelector(".blender-slot.dragging")
    if (!dragging) return
    const afterElement = getDragAfterRowElement(event.currentTarget, event.originalEvent.clientY, ".blender-slot:not(.dragging)")
    if (afterElement == null) event.currentTarget.appendChild(dragging)
    else event.currentTarget.insertBefore(dragging, afterElement)
    refreshBlenderSlots()
 })
 .on("keydown", ".blender-slot-num", (event) => {
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key]
    if (!step) return
    event.preventDefault()
    const slot = event.currentTarget.closest(".blender-slot")
    const queue = slot.parentElement
    const index = Array.from(queue.children).indexOf(slot)
    const other = queue.children[index + step]
    if (!other) return
    queue.insertBefore(step < 0 ? slot : other, step < 0 ? other : slot)
    commitBlenderOrder(true)
    document.querySelectorAll(".blender-slot-num")[index + step].focus()
 })
 .on("dragstart", ".sprout-ai-token-row", (event) => {
    event.currentTarget.classList.add("dragging")
 })
 .on("dragend", ".sprout-ai-token-row", (event) => {
    event.currentTarget.classList.remove("dragging")
    refreshSproutAITokenRows()
 })
 .on("dragover", "#sprout-ai-token-list", (event) => {
    event.preventDefault()
    const dragging = document.querySelector(".sprout-ai-token-row.dragging")
    if (!dragging) return
    const afterElement = getDragAfterRowElement(event.currentTarget, event.originalEvent.clientY, ".sprout-ai-token-row:not(.dragging):not([hidden])")
    if (afterElement == null) event.currentTarget.appendChild(dragging)
    else event.currentTarget.insertBefore(dragging, afterElement)
 })
