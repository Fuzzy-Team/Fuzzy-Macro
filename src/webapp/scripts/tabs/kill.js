async function loadKill(){
    switchSubtab("kill", document.getElementById(getActiveSubtab("activeKillSubtab", "kill-regular")))
    loadInputs(await loadAllSettings())
}

$("#kill-placeholder")
.load("../htmlImports/tabs/kill.html", loadKill) //load kill tab
.on("click", ".kill-tab-item", (event) => switchSubtab("kill", event.currentTarget)) //navigate between tabs
