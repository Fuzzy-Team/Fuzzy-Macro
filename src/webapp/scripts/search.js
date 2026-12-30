/*
=============================================
Settings search
=============================================
Searches the setting rows that are on the page right now, so it never has its own list to keep in step with the tabs.
A row is a <label> (the title) with the <p> after it (the description) and a control in the same form,
which is what buildStandardContainer and the hand-written rows all use.
The bond and ticket calculators have a label and a control but no description, and are searched too.
Rows the macro has hidden because they don't apply are left out, except sub-settings, which lead to the setting they belong to.
*/

const SEARCH_RESULT_LIMIT = 30;
const SEARCH_CONTROLS = "input, select, textarea, button, .custom-select, .keybind-input, .multi-checklist, .purple-button";

//where a row lives: its main tab, the sub-tab inside it, and the section heading above it
function searchRowPath(row, subTabCache) {
  const content = row.closest(".content");
  const mainTab = content && document.getElementById(content.id.replace("-placeholder", "-tab"));
  const panel = row.closest(".sub-tab-panel");
  let subTab = null;
  if (panel && content) {
    let tabItems = subTabCache?.get(content);
    if (!tabItems) {
      tabItems = Array.from(content.querySelectorAll('[class*="-tab-item"]'));
      subTabCache?.set(content, tabItems);
    }
    const panelBase = panel.id.replace(/-tab$/, "");
    subTab = tabItems.find((item) => item.id === panelBase);
  }
  const section = row.closest(".standard-container")?.querySelector("h2");
  return {
    content,
    panel,
    mainTab,
    subTab,
    // a card also says how many tasks are on, which is not part of its name
    names: [mainTab, subTab?.querySelector(".tab-name") || subTab, section].map((el) => el?.textContent.trim()).filter((name, i, names) => name && name !== names[i - 1]),
  };
}

//the hotbar slot a result opens: the open one, or the first with timer settings while the sprinkler's slot is open
function searchSlotPanel(panel) {
  const slots = Array.from(panel.parentElement.querySelectorAll(".game-hotbar-panel"));
  const open = slots.find((slot) => slot.matches(".active"));
  return open?.matches(".sprinkler-slot") ? slots.find((slot) => !slot.matches(".sprinkler-slot")) || open : open;
}

//hidden by the macro for this setup (not just inside a sub-tab that isn't open)
//a hidden sub-setting is still found, because the setting above it brings it back
function searchRowHidden(row, panel, content) {
  for (let el = row; el && el !== panel && el !== content; el = el.parentElement) {
    if (el.matches(".sub-settings[hidden]")) continue;
    if (el.matches(".game-hotbar-panel")) {
      if (el !== searchSlotPanel(el)) return true;
      continue;
    }
    if (getComputedStyle(el).display === "none") return true;
  }
  return false;
}

function searchSettings(query) {
  // the page calls a hotkey a keybind
  const words = query.toLowerCase().replace(/hot ?key/g, "keybind").split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const joinedWords = words.join(" ");
  const subTabCache = new Map();
  const results = [];
  for (const label of document.querySelectorAll(".content label:not(.checkbox-container)")) {
    const title = label.textContent.trim();
    const next = label.nextElementSibling;
    const hasDescription = next?.tagName === "P";
    const allowedForm = label.closest("#auto-allowed-fields") && label.closest("form");
    const calculatorField = label.closest(".bond-calc-input-group");
    if (!title || (!hasDescription && !allowedForm && !calculatorField)) continue;
    const row =
      hasDescription
        ? label.closest("form") || label.parentElement.parentElement
        : allowedForm
          ? allowedForm
          : label.parentElement.querySelectorAll(SEARCH_CONTROLS).length > 1
            ? next
            : label.parentElement;
    if (!row.matches?.(SEARCH_CONTROLS) && !row.querySelector(SEARCH_CONTROLS)) continue;
    if (hasDescription && row.querySelectorAll("label + p").length !== 1) continue;
    const description = hasDescription ? next.textContent.trim() : "";
    const path = searchRowPath(row, subTabCache);
    const lowerTitle = title.toLowerCase();
    const lowerPlace = path.names.join(" ").toLowerCase();
    const haystack = `${lowerTitle} ${lowerPlace} ${description.toLowerCase()}`;
    if (!words.every((word) => haystack.includes(word))) continue;
    if (path.subTab?.hidden || searchRowHidden(row, path.panel, path.content)) continue;
    // title matches first, then matches that need the section or tab name, then description matches
    const rank = lowerTitle.includes(joinedWords) ? 0 : words.every((w) => lowerTitle.includes(w)) ? 1 : words.every((w) => `${lowerTitle} ${lowerPlace}`.includes(w)) ? 2 : 3;
    results.push({ row, title, path, rank, order: results.length });
  }
  return results.sort((a, b) => a.rank - b.rank || a.order - b.order).slice(0, SEARCH_RESULT_LIMIT);
}

//open the row's tab and sub-tab, scroll to it and outline it for a moment
function showSearchResult({ row, path }) {
  // a hidden sub-setting can't be shown, so go to the setting it belongs to
  for (let group; (group = row.closest(".sub-settings[hidden]")); ) {
    const parent = group.parentElement;
    const unmet = Object.entries(JSON.parse(group.dataset.when)).map(([id, wanted]) => [document.getElementById(id), wanted])
      .find(([ele, wanted]) => parent.contains(ele) && !settingMatches(getInputValueFromElement(ele), wanted));
    row = unmet?.[0].closest("form") || parent.firstElementChild;
  }
  // rows can sit in collapsed sections, which have to open before the row can be seen
  for (let el = row.closest("details"); el; el = el.parentElement?.closest("details")) el.open = true;
  path.mainTab?.click();
  path.subTab?.click();
  const slotPanel = row.closest(".game-hotbar-panel:not(.active)");
  if (slotPanel) (slotPanel.matches(".boost-hotbar-panel") ? switchBoostHotbarSlot : switchHotbarBuffToolSlot)(Number(slotPanel.id.match(/\d/)[0]));
  // the tab switches above show and hide panels, so wait for the layout before scrolling
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      row.scrollIntoView({ block: "center" });
      const focusTarget = row.matches("input:not([type=hidden]), select, textarea, button")
        ? row
        : row.querySelector("input:not([type=hidden]), select, textarea, button");
      focusTarget?.focus({ preventScroll: true });
      row.classList.add("search-hit");
      setTimeout(() => row.classList.remove("search-hit"), 2000);
    })
  );
}

(function initSettingsSearch() {
  const input = document.getElementById("settings-search-input");
  const list = document.getElementById("settings-search-results");
  let results = [];
  let active = -1;

  //Command on macOS, Control everywhere else (the Windows key is Meta there and shouldn't count)
  input.nextElementSibling.textContent = isMac ? "⌘K" : "Ctrl+K";
  input.setAttribute("aria-keyshortcuts", isMac ? "Meta+K" : "Control+K");

  const setActive = (index) => {
    active = index;
    Array.from(list.children).forEach((item, i) => item.classList.toggle("active", i === index));
    if (index >= 0) {
      input.setAttribute("aria-activedescendant", list.children[index].id);
      list.children[index].scrollIntoView({ block: "nearest" });
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  };

  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    setActive(-1);
  };

  const choose = (index) => {
    if (!results[index]) return;
    const result = results[index];
    input.value = "";
    close();
    showSearchResult(result);
  };

  const render = () => {
    results = searchSettings(input.value);
    if (!input.value.trim()) {
      list.replaceChildren();
      return close();
    }
    const fragment = document.createDocumentFragment();
    if (!results.length) {
      const none = document.createElement("li");
      none.className = "settings-search-empty";
      none.textContent = "No settings found";
      fragment.appendChild(none);
    }
    results.forEach((result, i) => {
      const item = document.createElement("li");
      item.id = `settings-search-result-${i}`;
      item.setAttribute("role", "option");
      const title = document.createElement("span");
      title.className = "settings-search-title";
      title.textContent = result.title;
      const place = document.createElement("span");
      place.className = "settings-search-place";
      place.textContent = result.path.names.join(" › ");
      item.append(title, place);
      // mousedown, so the choice lands before the input loses focus and closes the list
      item.addEventListener("mousedown", (event) => {
        event.preventDefault();
        choose(i);
      });
      fragment.appendChild(item);
    });
    list.replaceChildren(fragment);
    // Top navigation opens a wider menu beside the tabs. Sidebar search uses the field's width.
    if (topNav) {
      const box = input.getBoundingClientRect();
      const width = Math.min(Math.max(box.width, 24 * parseFloat(getComputedStyle(document.documentElement).fontSize)), innerWidth - 16);
      list.style.top = `${box.bottom + 4}px`;
      list.style.width = `${width}px`;
      list.style.left = `${Math.max(8, Math.min(box.left, innerWidth - width - 8))}px`;
    }
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    setActive(results.length ? 0 : -1);
  };

  input.addEventListener("input", render);
  input.addEventListener("focus", () => input.value.trim() && render());
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const wasHidden = list.hidden;
      if (wasHidden) render();
      if (!results.length) return;
      if (wasHidden && event.key === "ArrowDown") return;
      setActive((active + (event.key === "ArrowDown" ? 1 : -1) + results.length) % results.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(active);
    } else if (event.key === "Escape") {
      event.preventDefault();
      if (list.hidden) input.blur();
      else close();
    }
  });

  // With top navigation the tabs move when the box closes, so it stays open until the click on a tab has landed
  if (topNav) {
    input.title = "Search settings";
    const tabs = document.getElementById("tabs-placeholder");
    tabs.addEventListener("mousedown", (event) => {
      if (document.activeElement === input) event.preventDefault();
    });
    tabs.addEventListener("click", () => input.blur());
  }

  // Cmd+K on macOS, Ctrl+K elsewhere, from anywhere except while a keybind is being recorded
  document.addEventListener("keydown", (event) => {
    if (event.key.toLowerCase() !== "k" || !(isMac ? event.metaKey : event.ctrlKey) || event.shiftKey || event.altKey) return;
    if (typeof keybindRecording !== "undefined" && keybindRecording) return;
    event.preventDefault();
    if (Array.from(document.querySelectorAll('.modal-overlay, [aria-modal="true"]')).some((el) => el.getClientRects().length)) return;
    input.focus();
    input.select();
    render();
  });
})();
