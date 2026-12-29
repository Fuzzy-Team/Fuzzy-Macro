async function loadKill(){
    openSplitPage("kill", document.getElementById(getActiveSubtab("activeKillSubtab", "kill-regular")))
    loadInputs(await loadAllSettings())
}

$("#kill-placeholder")
.load("../htmlImports/tabs/kill.html", () => {
    document.querySelectorAll("#kill-placeholder .split-settings").forEach(watchSections)
    return loadKill()
})
.on("click", ".kill-tab-item", (event) => openSplitPage("kill", event.currentTarget)) //navigate between pages
.on("change", "input[role=switch]", refreshTaskCards)
