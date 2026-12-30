async function loadKill(){
    openSplitPage("kill", document.getElementById(getActiveSubtab("activeKillSubtab", "kill-regular")))
    loadInputs(await loadAllSettings())
}

// the open Loot Priority popup: its mob, the profile it was read from and the mob's defaults
let mobLootOwner = null

// what can be listed: only tokens the model can see and loot may walk to
function mobLootNames(owner) {
    return fuzzyAITokenNames.filter((token) => !NOT_TOKENS.includes(token) && !owner.defaults.never.includes(token))
}

function mobLootDefaultOrder(owner) {
    const names = mobLootNames(owner)
    return owner.defaults.preferred.filter((token) => names.includes(token))
}

// empty lists show the default: the mob's drops and Token Link on, everything else off
async function renderMobLootRows(owner, preferred, ignored) {
    const names = mobLootNames(owner)
    if (!preferred.length && !ignored.length) {
        preferred = mobLootDefaultOrder(owner)
        ignored = names.filter((token) => !preferred.includes(token))
    }
    const list = document.getElementById("mob-ai-token-list")
    const state = orderedTokenState(names, preferred, ignored)
    return await renderTokenRows(list, "mob", state, TOKEN_GROUPS, "all", () => owner !== mobLootOwner)
}

async function openMobLootPopup(mob, title) {
    const owner = mobLootOwner = { mob }
    const save = document.getElementById("save-mob-ai-tokens-button")
    save.disabled = true
    try {
        const settings = await loadAITokenSettings(owner)
        owner.defaults = await eel.getMobLootDefaults(mob)()
        if (owner !== mobLootOwner) return
        const rendered = await renderMobLootRows(
            owner,
            parseTokenList(settings[`${mob}_loot_preferred_tokens`]),
            parseTokenList(settings[`${mob}_loot_ignored_tokens`]),
        )
        if (!rendered) return
    } catch (error) {
        if (owner !== mobLootOwner) return
        closeMobLootPopup()
        console.error("Failed to load the loot order:", error)
        alert("Could not load the saved loot order. Please try opening it again.")
        return
    }
    const modal = document.getElementById("mob-ai-token-modal")
    modal.querySelector("h3").textContent = `${title} Loot Priority`
    modal.style.display = "flex"
    save.disabled = false
}

async function saveMobLootPopup() {
    const owner = mobLootOwner
    if (!owner) return
    const list = document.getElementById("mob-ai-token-list")
    const save = document.getElementById("save-mob-ai-tokens-button")
    const tokens = readTokenRows(list)
    const snapshot = JSON.stringify(tokens)
    let preferred = tokens.filter((token) => token.enabled).map((token) => token.name).join(",")
    let ignored = tokens.filter((token) => !token.enabled).map((token) => token.name).join(",")
    // the default is stored as empty, so it keeps up with later changes to it
    if (preferred === mobLootDefaultOrder(owner).join(",")) preferred = ignored = ""
    save.disabled = true
    try {
        await eel.saveDictProfileSettings({
            [`${owner.mob}_loot_preferred_tokens`]: preferred,
            [`${owner.mob}_loot_ignored_tokens`]: ignored,
        }, owner.profile)()
    } catch (error) {
        console.error("Failed to save the loot order:", error)
        alert(`The loot order was not saved: ${error?.errorText || error}`)
        return
    } finally {
        if (owner === mobLootOwner) save.disabled = false
    }
    // rows edited while saving stay open to be saved
    if (owner === mobLootOwner && JSON.stringify(readTokenRows(list)) === snapshot) closeMobLootPopup()
}

async function resetMobLootPopup() {
    const owner = mobLootOwner
    if (!owner?.defaults) return
    const save = document.getElementById("save-mob-ai-tokens-button")
    save.disabled = true
    try {
        await renderMobLootRows(owner, [], [])
    } catch (error) {
        if (owner !== mobLootOwner) return
        console.error("Failed to load the default loot order:", error)
        alert("Could not load the default loot order. Please try again.")
    } finally {
        if (owner === mobLootOwner) save.disabled = false
    }
}

function closeMobLootPopup() {
    mobLootOwner = null
    hideTokenGroup()
    const modal = document.getElementById("mob-ai-token-modal")
    if (modal) modal.style.display = "none"
}

bindTokenRowMoves("#kill-placeholder", "mob")

$("#kill-placeholder")
.load("../htmlImports/tabs/kill.html", () => {
    document.querySelectorAll("#kill-placeholder .split-settings").forEach(watchSections)
    return loadKill()
})
.on("click", ".kill-tab-item", (event) => openSplitPage("kill", event.currentTarget)) //navigate between pages
.on("change", "input[role=switch]", refreshTaskCards)
.on("click", "#default-mob-ai-tokens-button", resetMobLootPopup)
.on("click", "#cancel-mob-ai-tokens-button", closeMobLootPopup)
.on("click", "#save-mob-ai-tokens-button", saveMobLootPopup)
