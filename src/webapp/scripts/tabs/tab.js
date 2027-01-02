/*
=============================================
Tab bar
=============================================
*/

function switchTab(event) {
    const tabName = event.currentTarget.id.split("-")[0]
    Array.from(document.getElementsByClassName("content")).forEach(x => {
        x.style.display = "none"
    })
    Array.from(document.getElementsByClassName("sidebar-item")).forEach(x => {
        x.classList.remove("active")
    })
    event.currentTarget.classList.add("active")
    document.getElementById(`${tabName}-placeholder`).style.display = "flex"

    localStorage.setItem("activeTab", event.currentTarget.id)
}

//falls back when the saved subtab no longer exists (renamed or merged)
function getActiveSubtab(storageKey, fallbackTabId) {
    const saved = localStorage.getItem(storageKey)
    return saved && document.getElementById(saved) ? saved : fallbackTabId
}

//subtab bar: items are ".{prefix}-tab-item" and each shows the panel "#{item id}-tab"
function switchSubtab(prefix, target) {
    localStorage.setItem(`active${prefix[0].toUpperCase()}${prefix.slice(1)}Subtab`, target.id)
    Array.from(document.getElementsByClassName(`${prefix}-tab-item`)).forEach(x => {
        x.classList.remove("active")
        const panel = document.getElementById(`${x.id}-tab`)
        if (panel) panel.style.display = "none"
    })
    target.classList.add("active")
    const tab = document.getElementById(`${target.id}-tab`)
    if (tab) {
        tab.style.display = tab.classList.contains("split-panel") ? "flex" : "block"
        tab.scrollTo(0, 0)
    }
}

/*
Section shortcuts: a .split-sections row whose [data-section] buttons jump to the headings with those ids
in the .split-settings beside it
*/
function findSection(settings, id) {
    const section = settings.querySelector(`#${CSS.escape(id)}`)?.closest(".standard-container")
    return section?.offsetParent ? section : null
}

//mark the section at the top of the settings; one that was jumped to stays marked until the user scrolls,
//because the last sections are too short to reach the top
function updateSections(settings) {
    if (!settings?.offsetParent) return
    const buttons = Array.from(settings.parentElement.querySelectorAll(".split-sections button"))
    const top = settings.getBoundingClientRect().top + 24
    let current = ""
    for (const button of buttons) {
        const section = findSection(settings, button.dataset.section)
        if (section && (!current || section.getBoundingClientRect().top <= top)) current = button.dataset.section
    }
    const jumped = settings.dataset.jumped
    if (jumped && findSection(settings, jumped)) current = jumped
    buttons.forEach((button) => {
        if (button.dataset.section === current) button.setAttribute("aria-current", "true")
        else button.removeAttribute("aria-current")
    })
}

function jumpToSection(settings, id) {
    const section = findSection(settings, id)
    if (!section) return
    settings.dataset.jumped = id
    updateSections(settings)
    settings.scrollTo({
        top: settings.scrollTop + section.getBoundingClientRect().top - settings.getBoundingClientRect().top,
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    })
}

function watchSections(settings) {
    settings.addEventListener("scroll", () => updateSections(settings), { passive: true })
    for (const type of ["wheel", "touchmove", "mousedown", "keydown", "focusin"]) {
        settings.addEventListener(type, () => { settings.dataset.jumped = "" }, { passive: true })
    }
    settings.parentElement.querySelector(".split-sections")?.addEventListener("click", (event) => {
        const button = event.target.closest("[data-section]")
        if (button) jumpToSection(settings, button.dataset.section)
    })
}

//open the page of a card in a .split-page
function openSplitPage(prefix, card) {
    switchSubtab(prefix, card)
    document.querySelectorAll(`.${prefix}-tab-item`).forEach((x) => x.setAttribute("aria-current", String(x === card)))
    const settings = document.querySelector(`#${card.id}-tab .split-settings`)
    settings.scrollTo(0, 0)
    settings.dataset.jumped = ""
    updateSections(settings)
}

//Collect, Kill, Boost and Quests: what each card says is on, and which pictures are dimmed.
//a card with data-task stands for that one task, whatever other tasks its page has
function refreshTaskCards() {
    document.querySelectorAll(".collect-tab-item, .kill-tab-item, .boost-tab-item, #quests-givers, #quests-items").forEach((card) => {
        const switches = Array.from(document.querySelectorAll(`#${card.id}-tab input[role="switch"]`))
            .filter((input) => input.closest(".task-tile, .task-heading, .task-enable, .quest-giver") && !input.closest(".beesmas-off .beesmas-only"))
        if (!switches.length) return // a page of settings with no tasks says what it is instead
        switches.forEach((input) => input.closest("form").classList.toggle("off", !input.checked))
        const task = card.dataset.task
        const tasks = task ? switches.filter((input) => input.id === task) : switches
        const on = tasks.filter((input) => input.checked).length
        const state = tasks.length === 1 ? (on ? "On" : "Off") : `${on} of ${tasks.length} on`
        if (task) card.classList.toggle("off", !on)
        describeCard(card.id, state)
    })
}

//the line under a card's name
function describeCard(id, text) {
    const card = document.getElementById(id)
    if (!card) return
    card.querySelector("small").textContent = text
    card.title = `${card.querySelector(".tab-name").textContent} (${text})`
    card.setAttribute("aria-label", card.title)
}

//highlight a hotbar slot button and show its panel
function switchHotbarSlot(prefix, buttonId, panelId) {
    Array.from(document.getElementsByClassName(`${prefix}-slot`)).forEach(x => x.classList.remove("active"))
    Array.from(document.getElementsByClassName(`${prefix}-panel`)).forEach(x => x.classList.remove("active"))

    const button = document.getElementById(buttonId)
    const panel = document.getElementById(panelId)
    if (!button || !panel) return

    button.classList.add("active")
    panel.classList.add("active")
    document.querySelectorAll(`.${prefix}-slot`).forEach((x) => x.setAttribute("aria-current", String(x === button)))
}

//briefly mark a reset button active (ignoring clicks meanwhile) and run fn
function flashButton(el, fn) {
    if (el.classList.contains("active")) return
    el.classList.add("active")
    const clear = () => setTimeout(() => el.classList.remove("active"), 700)
    let result
    try {
        result = fn()
    } catch (error) {
        clear()
        throw error
    }
    if (result && typeof result.then === "function") {
        result.then(clear, clear)
    } else {
        clear()
    }
}

//icon-only tabs show their name on hover
function nameTabs() {
    const iconsOnly = topNav || document.documentElement.classList.contains("sidebar-collapsed")
    document.querySelectorAll("#tabs-placeholder .sidebar-item").forEach(x => {
        x.title = iconsOnly ? x.getAttribute("aria-label") : ""
    })
    const toggle = document.getElementById("sidebar-toggle")
    if (!toggle) return
    toggle.title = iconsOnly ? "Expand sidebar" : "Collapse sidebar"
    toggle.setAttribute("aria-label", toggle.title)
    toggle.setAttribute("aria-expanded", String(!iconsOnly))
}

//a tiny window has no room for an open sidebar, so it closes until the window grows again or the user opens it
let sidebarFitsTiny = false
function fitSidebar() {
    const root = document.documentElement
    const tiny = root.classList.contains("tiny")
    if (topNav || tiny === sidebarFitsTiny) return
    sidebarFitsTiny = tiny
    root.classList.toggle("sidebar-collapsed", tiny || localStorage.getItem("sidebarCollapsed") === "true")
    nameTabs()
}
fitSidebar()

$("#sidebar-toggle").on("click", () => {
    const collapsed = document.documentElement.classList.toggle("sidebar-collapsed")
    if (!document.documentElement.classList.contains("tiny")) localStorage.setItem("sidebarCollapsed", collapsed)
    nameTabs()
})

$("#tabs-placeholder")
    .load("../htmlImports/persistent/tabs.html", function () {
        nameTabs()
        // Restore active tab
        const activeTabId = localStorage.getItem("activeTab")
        if (activeTabId) {
            const tab = document.getElementById(activeTabId)
            if (tab) {
                tab.click()
            }
        }
    })
    .on("click", ".sidebar-item", switchTab)
