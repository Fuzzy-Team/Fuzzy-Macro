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
        tab.style.display = "block"
        tab.scrollTo(0, 0)
    }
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
}

//briefly mark a reset button active (ignoring clicks meanwhile) and run fn
function flashButton(el, fn) {
    if (el.classList.contains("active")) return
    fn()
    el.classList.add("active")
    setTimeout(() => el.classList.remove("active"), 700)
}
$("#tabs-placeholder")
    .load("../htmlImports/persistent/tabs.html", function () {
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
