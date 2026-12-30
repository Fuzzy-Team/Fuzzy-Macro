//use javascript to add html elements
//avoids repetition of building the same elements

//commonly used
const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const isLinux = /Linux/.test(navigator.platform || navigator.userAgent);
const slotArray = [1, 2, 3, 4, 5, 6, 7];

function toTitleCase(str) {
  return str.replace(
    /\w\S*/g,
    text => text.charAt(0).toUpperCase() + text.substring(1).toLowerCase()
  );
}

const stripHTMLTags = str => str.replace(/<[^>]*(?:>|$)/g, '');
const saveGeneralTriggerFunction = "saveSetting(this, 'general')";
const saveProfileTriggerFunction = "saveSetting(this, 'profile')";

function settingSwitch(id, title, desc, triggerFunction = saveProfileTriggerFunction) {
  return { id, title, desc, type: { name: "switch", label: title, triggerFunction } };
}

function settingTextbox(id, title, desc, inputType = "int", inputLimit, triggerFunction = saveProfileTriggerFunction, extra) {
  const type = { name: "textbox", inputType, triggerFunction };
  if (inputLimit) type.inputLimit = inputLimit;
  if (extra) Object.assign(type, extra);
  return { id, title, desc, type };
}

function settingDropdown(id, title, desc, data, triggerFunction = saveProfileTriggerFunction, length) {
  const type = { name: "dropdown", data, triggerFunction };
  if (length) type.length = length;
  return { id, title, desc, type };
}

// a dropdown with too many options to scroll through: typing while it is open filters them
function settingSearchDropdown(...args) {
  const setting = settingDropdown(...args);
  setting.type.search = true;
  return setting;
}

// a few short options are all shown as buttons. Lists filled in later start empty and stay dropdowns.
// choices: "" keeps a dropdown, for options whose names change
function fitsButtons({ name, multiple, choices, data }) {
  if (name !== "dropdown" || multiple || choices !== undefined) return false;
  const labels = data.map((option) => stripHTMLTags(String(optionValueAndLabel(option)[1])));
  return labels.length > 1 && labels.length < 6 && labels.join("").length <= 38;
}

// a choice that needs a picture and a line of explanation. cards: [{ value, name, icon, hint }]
function settingCards(id, title, desc, cards, triggerFunction = saveProfileTriggerFunction) {
  const data = cards.map(({ value, name, icon, hint }) => ({ value, label: `${icon}<b>${name}</b><small>${hint}</small>` }));
  return { id, title, desc, type: { name: "dropdown", choices: "cards", data, triggerFunction, label: title } };
}

// a hotbar slot, picked from a small hotbar. find: the button that saves 0, which looks for the item instead
function settingSlot(id, title, desc, find, triggerFunction = saveProfileTriggerFunction) {
  return { id, title, desc, type: slotPickerType(title, find, triggerFunction) };
}

function slotPickerType(label, find, triggerFunction = saveProfileTriggerFunction) {
  const data = slotArray.map((slot) => ({ value: slot, label: `<b>${slot}</b><img alt="" draggable="false" hidden>` }));
  if (find) data.unshift({ value: 0, label: find });
  return { name: "dropdown", choices: "slots", data, triggerFunction, label };
}

// where in the field to start: the direction from the center on a pad of arrows, then how far to go that way.
// fieldId: the setting that names the field, for the distance in flowers (see updateStartLocations)
function settingStartLocation(id, distanceId, fieldId, triggerFunction = saveProfileTriggerFunction) {
  const data = ["Upper Left", "Top", "Upper Right", "Left", "Center", "Right", "Lower Left", "Bottom", "Lower Right"].map((name, i) => {
    const angle = Math.atan2(Math.floor(i / 3) - 1, i % 3 - 1) * 180 / Math.PI;
    const icon = name === "Center" ? '<circle cx="12" cy="12" r="3.5"/>' : `<path transform="rotate(${angle} 12 12)" d="M5 12h14M13 6l6 6-6 6"/>`;
    return { value: name.toLowerCase(), title: name, label: `<svg viewBox="0 0 24 24" aria-hidden="true">${icon}</svg>` };
  });
  const distances = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
  return withSubSettings({
    id, title: "Start Location", desc: `Direction from the center of the field<b data-start-name="${id}"></b>`,
    type: { name: "dropdown", choices: "pad", data, triggerFunction, label: "Start Location" },
  }, "!center", [{
    id: distanceId, title: "Distance",
    desc: `How far from the center. 10 is the edge<b data-start-flowers='${JSON.stringify([id, distanceId, fieldId])}'></b>`,
    type: { name: "dropdown", choices: "buttons", data: distances, triggerFunction, label: "Distance" },
  }]);
}

// a button in a row. It is outlined; main fills it, for the page's main action
function settingButton(id, title, desc, text, triggerFunction, main = false) {
  return { id, title, desc, type: { name: "button", text, triggerFunction, main } };
}

// a second slot picker for a setting that lives elsewhere. Changing either changes both. settingId works on other inputs too
function sharedSlot(settingId, id, title, desc, find, triggerFunction) {
  return { ...settingSlot(id, title, desc, find, triggerFunction), settingId };
}

// Settings that only matter for some choices of another setting: they sit indented below it, and are hidden otherwise.
// when: the value `parent` needs (see settingMatches), or an object of setting ids and the value each needs. {} always shows them
function withSubSettings(parent, when, settings) {
  const conditions = when && typeof when === "object" && !Array.isArray(when) ? when : { [parent.id]: when };
  return { ...parent, subSettings: [...(parent.subSettings || []), { conditions, settings }] };
}

function subSettingsHTML(conditions, html) {
  return `<div class="sub-settings" data-when='${JSON.stringify(conditions)}'>${html}</div>`;
}

// wanted: true or false, a value, a list of values, "!value" for anything else, or ">0"
function settingMatches(value, wanted) {
  if (typeof wanted === "boolean") return value === wanted;
  if (Array.isArray(wanted)) return wanted.includes(value);
  if (wanted === ">0") return Number(value) > 0;
  return wanted.startsWith("!") ? value !== wanted.slice(1) : value === wanted;
}

//id: id of input element
/*
    type property: the type of input element
    checkbox:
    type: {
        name: "checkbox",
        triggerFunction: "saveData()"
    }
    dropdown:
    type: {
        name: "dropdown",
        data: ["a","b","c"],
        triggerFunction: "saveData()",
        length: 13, //in rem units, defaults to 10 if not included
        multiple: true, // optional multi-select behavior
        maxSelections: 5, // optional max selected items for multi-select dropdowns
        choices: "buttons" // optional, shows every option: "buttons", "cards", "slots" or "pad"
    }
    textbox:
    type: {
        name: "textbox",
        length: 13, //in rem units, defaults to 10 if not included
        triggerFunction: "saveData()",
        inputType: "float", //restrict the input values to only certain characters. Options are: string, float, int
        inputLimit: 5 //restrict the maximum number of characters allowed. If set to 0 or not included, no limit 
    }
    button:
    type: {
        name: "button",
        triggerFunction: "func()",
        text: "reset" //button text
        length: 10, //button width in rem
        main: true //filled with the accent colour instead of outlined
    }
    color: (#RRGGBB hex textbox plus a picker, for the Custom theme)
    type: {
        name: "color",
        label: "Background" //names the inputs for screen readers
    }
    multicheck:
    type: {
        name: "multicheck",
        data: ["a", "b"],
        triggerFunction: "saveData()"
    }
*/

//split a dropdown or checklist option into its saved value and its label
//an option is a string or number, or an object of the form { label: "Visible", value: "internal" }
function optionValueAndLabel(option) {
  let value = option;
  let display = option;
  if (option && typeof option === "object") {
    if (option.hasOwnProperty("value")) value = option.value;
    if (option.hasOwnProperty("label")) display = option.label;
  }
  if (typeof value === "string") {
    //remove HTML tags and emojis
    value = stripHTMLTags(value).replace(/[^\p{L}\p{N}\p{P}\p{Z}\p{Sm}^$\n]/gu, "").trim().toLowerCase();
  }
  return [value, display];
}

//create option elements in a already existing dropdown
//id: id of dropdown element
//data: array of values to set
function setDropdownData(id, data) {
  //create the html (normalize data-value to match buildInput processing)
  const parts = [];
  data.forEach((x) => {
    const [value, display] = optionValueAndLabel(x);
    parts.push(`<div class = "option" role="option" data-value = "${value}">${display}</div>`);
  });
  const container = document.getElementById(id);
  if (container && container.children[1] && container.children[1].children[0]) {
    container.children[1].children[0].innerHTML = parts.join("");
  }
}

function toggleMultiCheckOption(option, event) {
  if (event) {
    event.preventDefault();
    event.stopPropagation();
  }
  const input = option.querySelector("input[type='checkbox']");
  if (!input) return;
  const list = option.closest(".multi-checklist");
  const maxSelections = Number(list?.dataset?.maxSelections || 0);
  const willCheck = !input.checked;
  if (willCheck && maxSelections > 0) {
    const selected = Array.from(list.querySelectorAll("input[type='checkbox']:checked"));
    if (selected.length >= maxSelections) {
      alert(`You can pick up to ${maxSelections} here. Unpick one first.`);
      return;
    }
  }
  input.checked = willCheck;
  input.dispatchEvent(new Event("change"));
}

// a dropdown with every option on show. It has the same parts, so the same code reads, sets and saves it
function choicesHTML(id, { choices, data, triggerFunction, label, default: initial = "" }) {
  return `
        <div data-onchange="${triggerFunction}" id="${id}" class="custom-select choices choice-${choices} poppins-regular" data-default="${initial}" data-multiple="false">
            <div hidden><div class="value" data-value="none">None</div></div>
            <div><div class="choice-list" role="radiogroup" aria-label="${stripHTMLTags(label)}">${data.map((option, i) => {
    const [value, display] = optionValueAndLabel(option);
    return `<button type="button" class="option" role="radio" aria-checked="false" tabindex="${i ? -1 : 0}" data-value="${value}"${option.title ? ` title="${option.title}" aria-label="${option.title}"` : ""}>${display}</button>`;
  }).join("")}</div></div>
        </div>`;
}

function buildInput(id, type) {
  if (type.name == "switch") {
    return switchHTML(id, type.label, type.triggerFunction);
  } else if (type.name == "checkbox") {
    return `<label class="checkbox-container" style="margin-top: 0.6rem;">
                    <input type="checkbox" id = ${id} onchange="${type.triggerFunction}">
                    <span class="checkmark"></span>
                </label>`;
  } else if (type.choices) {
    return choicesHTML(id, type);
  } else if (type.name == "dropdown") {
    const defaultDataValue = type.multiple ? "[]" : "none";
    const parts = [`
        <div data-onchange="${type.triggerFunction
      }" id = ${id} class="custom-select${type.search ? " searchable" : ""} poppins-regular" data-default="${type.default ?? ""}" data-multiple="${type.multiple ? "true" : "false"}" data-max-selections="${type.maxSelections ? type.maxSelections : 0}" style="width: ${type.length ? type.length : 10
      }rem; margin-top: 0.6rem;">
            <div class="select-area" tabindex="0" role="combobox" aria-haspopup="listbox" aria-controls="${id}-options" aria-expanded="false"${type.label ? ` aria-label="${type.label}"` : ""}>
                <div class = "value" data-value='${defaultDataValue}'>None</div>${type.search ? `
                <input type="text" class="dropdown-search" placeholder="Search" aria-label="Search" aria-autocomplete="list" aria-controls="${id}-options" autocomplete="off" spellcheck="false">` : ""}
                <div class = "chevron"></div>
            </div>
            <div class="select-menu-relative">
                <div class="select-menu" id="${id}-options" role="listbox" style="display: none;">
        `];
    for (let i = 0; i < type.data.length; i++) {
      const [value, display] = optionValueAndLabel(type.data[i]);
      parts.push(`<div class = "option" role="option" data-value = "${value}">${display}</div>`);
    }
    parts.push(`</div>
            </div>
        </div>`);
    return parts.join("");
  } else if (type.name == "textbox") {
    let html = `<input type="text" id="${id}" style="width: ${type.length ? type.length : 10
      }rem; margin-top: 0.6rem;" class="poppins-regular textbox" data-input-type="${type.inputType
      }" data-input-limit="${type.inputLimit ? type.inputLimit : 0
      }"${type.allowNegative ? ' data-allow-negative="1"' : ""} onkeypress="return textboxRestriction(this, event)" onchange="${type.triggerFunction
      }">`;
    return html;
  } else if (type.name == "color") {
    // a #RRGGBB textbox (the saved value) with a colour picker beside it
    return `<div style="display:flex; align-items:center; gap:0.5rem; margin-top:0.6rem;">
            <input type="color" class="color-swatch" data-color-for="${id}" value="#000000" aria-label="${type.label} color picker" onchange="pickCustomColor(this)">
            <input type="text" id="${id}" name="${id}" class="poppins-regular textbox" style="width:7rem; margin:0;" maxlength="7" spellcheck="false" autocomplete="off" placeholder="#RRGGBB…" aria-label="${type.label} hex color" onchange="saveCustomColor(this)">
          </div>`;
  } else if (type.name == "textbox_with_button") {
    // composite control: an input plus a button on the same line
    // no extra top margin, so the control lines up with the label text
    let html = `<div style="display:flex; align-items:center; gap:0.5rem; margin:0;">
            <input type="text" id="${type.inputId}" style="width: ${type.inputWidth}rem; height: 2.2rem; padding: 0.35rem 0.5rem; box-sizing: border-box; margin:0;" class="poppins-regular textbox" data-input-type="${type.inputType}" data-input-limit="${type.inputLimit}" onkeypress="return textboxRestriction(this, event)" onchange="">
            <div id="${type.buttonId}" class="bar-button" onclick="${type.buttonFunction}" style="width: ${type.buttonWidth}rem; height: 2.2rem; display: inline-flex; white-space: nowrap; align-items: center; justify-content: center; padding: 0.35rem 0.6rem; box-sizing: border-box; margin:0; cursor: pointer;">${type.buttonText}</div>
          </div>`;
    return html;
  } else if (type.name == "button") {
    // fixed control height for buttons to align with inputs
    let html = `<button type="button" id = "${id}" class="${type.main ? "purple-button" : "bar-button"}" onclick="${type.triggerFunction
      }" style="width: ${type.length ? type.length : 'auto'}rem; display: inline-flex; align-items: center; justify-content: center; white-space: nowrap; height: 2.2rem; padding: 0 0.6rem; box-sizing: border-box; cursor: pointer;">${type.text
      }</button>`;
    return html;
  } else if (type.name == "keybind") {
    const keybindWidth = type.length ? type.length : 10;
    let html = `<div style="display: flex; align-items: center; gap: 0.5rem;">
        <div id="${id}" class="keybind-input poppins-regular" style="width: ${keybindWidth}rem; " onclick="startKeybindRecording('${id}')" data-trigger-function="${type.triggerFunction}">
            <span class="keybind-display">Click to record</span>
        </div>
        <button type="button" class="bar-button" onclick="clearKeybind('${id}', event)" title="Clear this keybind">Clear</button>
      </div>`;
    return html;
  } else if (type.name == "multicheck") {
    const triggerFunction = type.triggerFunction
      ? type.triggerFunction.replaceAll("this", `document.getElementById('${id}')`)
      : "";
    const variantClass = type.variant
      ? ` ${String(type.variant).split(/\s+/).filter(Boolean).map((x) => `multi-checklist-${x}`).join(" ")}`
      : "";
    const showTileLabel = /(^|\s)(report-buffs|stickers|rewards)(\s|$)/.test(type.variant || "");
    const maxSelectionsAttr = type.maxSelections ? ` data-max-selections="${type.maxSelections}"` : "";
    // inverted: a lit tile means enabled, and the saved list holds the tiles left unlit
    const invertAttr = type.inverted ? ` data-inverted="true"` : "";
    const typeLabels = {
      normal: "Memory Match",
      mega: "Mega Memory Match",
      extreme: "Extreme Memory Match",
      winter: "Winter Memory Match",
    };
    const typeBadges = {
      normal: "N",
      mega: "M",
      extreme: "E",
      winter: "W",
    };
    const parts = [`<div id="${id}" class="multi-checklist${variantClass}"${maxSelectionsAttr}${invertAttr} style="margin-top: 0.6rem;">`];
    for (let i = 0; i < type.data.length; i++) {
      const item = type.data[i];
      const [value, display] = optionValueAndLabel(item);
      let image = "";
      let firstType = "";
      let types = [];
      if (item && typeof item === "object") {
        if (item.hasOwnProperty("image")) image = item.image;
        if (item.hasOwnProperty("first_type")) firstType = item.first_type;
        if (Array.isArray(item.types)) types = item.types;
      }
      const labelHtml = showTileLabel ? `<span class="multi-check-label">${display}</span>` : "";
      const imageHtml = image ? `<img src="${image}" alt="${display}" draggable="false">${labelHtml}` : `<span>${display}</span>`;
      const badgeText = types.length
        ? types.map((type) => typeBadges[type] || type).join("/")
        : (firstType ? String(firstType).replace(" Memory Match", "").trim() : "");
      const name = stripHTMLTags(display);
      const title = types.length
        ? `${name} - found in ${types.map((type) => typeLabels[type] || type).join(", ")}`
        : (firstType ? `${name} - first found in ${firstType}` : name);
      const badgeHtml = badgeText ? `<span class="multi-check-badge">${badgeText}</span>` : "";
      parts.push(`<div class="multi-check-option" onclick="toggleMultiCheckOption(this, event)" onmousedown="event.stopPropagation()">
        <input type="checkbox" value="${value}" onchange="${triggerFunction}" tabindex="-1"${type.inverted ? " checked" : ""}>
        <span class="multi-check-tile" title="${title}">${imageHtml}${badgeHtml}</span>
      </div>`);
    }
    parts.push(`</div>`);
    return parts.join("");
  }
}

//parentElement: the parentElement to add the container to
//build a standard container for settings
//title: title of container
//settings: an array of objects
/*
[
    {
        id: "field-enable",
        title: "enable task",
        desc: "Enable gathering in field",
        type: input-type-object-here
    }
]
*/
// Sections with a matching docs page get a Guide button in their heading.
const SECTION_GUIDES = {
  "Gather Field": "using-the-macro/gathering-and-converting",
  "Converting": "using-the-macro/gathering-and-converting",
  "AI Models": "using-the-macro/ai-gathering",
  "Joining": "troubleshooting/rejoining",
  "Updates": "using-the-macro/updates",
  "Export Debug": "troubleshooting/getting-support",
  "Setup": "discord-setup/discord-bot-setup",
  "Hourly / Session Reports": "discord-setup/reports-and-pings",
  "Stream": "discord-setup/stream-setup",
};

// The label is drawn by CSS so settings search does not read it as part of the heading.
function docsButton(page) {
  return `<button type="button" class="docs-link" data-docs="${page}" aria-label="Open the guide" title="Open the guide"></button>`;
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-docs]");
  if (link) eel.openDocs(link.dataset.docs)();
});

function buildStandardContainer(parentElement, title, desc, settings) {
  const parts = [`
        <div class = "poppins-medium standard-container" style="display: block; justify-items: unset; padding-top: 1rem;">
            <h2 id="${title.toLowerCase().replaceAll(" ", "-")}">${title}${SECTION_GUIDES[title] ? docsButton(SECTION_GUIDES[title]) : ""}</h2>
            <p style = "font-weight:500; font-size:1rem;">${desc}</p>
            <div class="seperator"></div>
    `];
  parts.push(settings.map(settingRowHTML).join(""));
  parts.push("</div>");
  parentElement.insertAdjacentHTML("beforeend", parts.join(""));
}

// one setting, and any settings that belong to it
function settingRowHTML(e, i) {
  if (e.subSettings) {
    const { subSettings, ...setting } = e;
    return `<div class="sub-group${e.type.choices === "pad" ? " pad-group" : ""}">${settingRowHTML(setting, i)}${subSettings.map((group) =>
      subSettingsHTML(group.conditions, group.settings.map(settingRowHTML).join(""))).join("")}</div>`;
  }
  const type = fitsButtons(e.type) ? { ...e.type, choices: "buttons", label: e.title } : e.type;
  //adjust padding right on the form based on the input type
  const inputPadding = {
    checkbox: "10%",
    switch: "10%",
    dropdown: "5%",
    textbox: "5%",
    color: "5%",
    button: "5%",
    keybind: "5%",
    multicheck: "5%",
  };

  if (e.type.name === "separator") {
    return `
        <div class="seperator" style="margin-top: 1.5rem;"></div>
        <p style="font-weight:600; font-size:1rem; margin: 1rem 0 0.5rem;">${e.title}</p>
        ${e.desc ? `<p style="font-size:0.9rem; opacity:0.8; margin:0;">${e.desc}</p>` : ""}
      `;
  }

  //note: if i > 0, set a margin-top
  //if the control is a standalone button, vertically center the left text block
  const isSingleButton = e.type.name === "button";
  const isMultiCheck = e.type.name === "multicheck" || type.choices === "cards";
  const alignItems = isSingleButton ? "center" : "flex-start";
  const leftDivStyle = isSingleButton ? "display:flex; flex-direction:column; justify-content:center;" : "";
  const formDirection = isMultiCheck ? "column" : "row";
  const formPaddingRight = isMultiCheck ? "0" : inputPadding[e.type.name];
  const leftWidth = isMultiCheck ? "100%" : "70%";
  const elementTag = e.type.name === "multicheck" ? "div" : "form";
  const input = buildInput(e.id, type);
  return `
      <${elementTag} style="display: flex; flex-direction:${formDirection}; align-items:${alignItems}; justify-content: space-between; padding-right: ${formPaddingRight
      }; ${i ? "margin-top:1rem" : ""};" ${type.choices ? `class="${type.choices === "cards" ? "cards-row" : "choice-row"}"` : ""} ${elementTag === "form" ? 'onsubmit="return false"' : ""}>
        <div style="width: ${leftWidth}; ${leftDivStyle}">
          <label>${e.title}</label>
          <p>${e.desc}</p>
        </div>
        ${e.settingId ? input.replace(/<(div|input)/, `<$1 data-setting-id="${e.settingId}"`) : input}
      </${elementTag}>
      `;
}

// an on/off switch without a row of its own
function switchHTML(id, name, triggerFunction = saveProfileTriggerFunction) {
  return `<label class="checkbox-container switch">
                <input type="checkbox" role="switch" id="${id}" aria-label="${name}" onchange="${triggerFunction}">
                <span class="checkmark"></span>
            </label>`;
}

// one slot of the in-game hotbar on Boost and Hotbar Buff; drawGameSlot fills it in
function gameSlotHTML(id, className, slot, onclick) {
  return `<button type="button" id="${id}" class="game-hotbar-slot ${className}" onclick="${onclick}">
            <span class="game-slot-frame"><span class="game-slot-item"></span><b>${slot}</b><i></i></span>
            <span class="game-slot-name"></span>
            <small></small>
          </button>`;
}

// a task's row: its picture, name, description and on/off switch. Tasks with settings of their own get a heading.
function taskRowHTML({ id, title, desc, type }, heading) {
  const special = {
    sprouts_enable: "collect_sprouts",
    sticker_sprout_watch: "collect_sticker_sprout",
    Auto_Field_Boost: "auto_field_boost",
    stump_tap: "gather_stump",
    pine_tap: "gather_pine_tree",
    tad_alt_sync_enabled: "quest_honey_bee",
    pattern_sync_enabled: "collect_wealth_clock",
  }[id];
  const keys = [
    special,
    id,
    `collect_${id}`,
    `kill_${id}`,
    `badge_${id.replace(/_badge$/, "")}`,
    `gather_${id.replace(/^stinger_/, "")}`,
  ];
  // some tasks are named after their setting (spider), and two elements can't share an id
  const headingId = heading && heading.toLowerCase().replaceAll(" ", "-");
  return `
        <form class="${heading ? "task-heading" : "task-tile"}" title="${stripHTMLTags(desc)}" onsubmit="return false">
            ${itemIcon(TASK_ICONS, keys.find((key) => TASK_ICONS[key]), title)}
            <div class="task-text">
                ${heading ? `<h2${headingId === id ? "" : ` id="${headingId}"`}>${heading}</h2>` : ""}
                <label for="${id}">${title}</label>
                <p>${desc}</p>
            </div>
            ${switchHTML(id, heading || title, type.triggerFunction)}
        </form>`;
}

// things that are only on or off, side by side, then any settings they share
function buildTaskTiles(parent, title, desc, tasks, settings = [], className = "") {
  buildStandardContainer(parent, title, desc, settings);
  parent.lastElementChild
    .querySelector(".seperator")
    .insertAdjacentHTML("afterend", `<div class="task-tiles ${className}">${tasks.map((task) => taskRowHTML(task)).join("")}</div>`);
}

// one of several tasks on a page, with its settings below it
function buildTaskSection(parent, name, task, settings) {
  buildStandardContainer(parent, name, "", settings);
  parent.lastElementChild.querySelector("h2").outerHTML = taskRowHTML(task, name);
}

// a page for one task. The page's heading already names it, so its switch goes there and its settings follow.
// name: a heading for those settings, on a page with more sections. tiles: things that are only on or off
function buildTaskPage(parent, name, task, settings, tiles = []) {
  addTaskSwitch(parent, task);
  const intro = `${task.desc}.`;
  if (tiles.length) buildTaskTiles(parent, name, intro, tiles, settings, "names-only");
  else buildStandardContainer(parent, name, intro, settings);
}

function addTaskSwitch(parent, task) {
  parent.closest(".split-panel").querySelector(".split-header").insertAdjacentHTML("beforeend", `
      <form class="task-enable" title="${stripHTMLTags(task.desc)}" onsubmit="return false">
        <label for="${task.id}">Enable Task</label>
        <p>${task.desc}</p>
        ${switchHTML(task.id, task.title, task.type.triggerFunction)}
      </form>`);
}

// the cards of a .split-page. rows: a heading, or [page, picture, name, { task, modes, text }]
function buildSplitCards(prefix, rows) {
  document.querySelector(`#${prefix}-placeholder .split-cards`).innerHTML = rows.map((row) => {
    if (typeof row === "string") return `<h3 class="split-group">${row}</h3>`;
    const [id, icon, name, { task, modes, text = "" } = {}] = row;
    return `
      <button type="button" id="${prefix}-${id}" class="${prefix}-tab-item split-card" title="${name}" aria-label="${name}"${task ? ` data-task="${task}"` : ""}${modes ? ` data-modes="${modes}" hidden` : ""}>
        <img class="item-icon" src="assets/${icon.includes("/") ? icon : `items/tasks/${icon}.png`}" alt="" draggable="false">
        <div class="split-card-text split-wide"><span class="tab-name">${name}</span><small>${text}</small></div>
      </button>`;
  }).join("");
}

// the page a card opens, named after it (Planters also has one for when they are off). Returns the element its settings go in.
// sections: headings to jump to, as a name or [name, short name, long name]. hotbar: room for the hotbar's slots
function splitPanel(id, { docs, sections = [], hotbar, untitled } = {}) {
  const buttons = sections.map((section) => {
    const [name, short, long = name] = [].concat(section);
    const label = short ? `<span class="long-label">${long}</span><span class="short-label">${short}</span>` : name;
    return `<button type="button" data-section="${name.toLowerCase().replaceAll(" ", "-")}"${short ? ` title="${name}"` : ""}>${label}</button>`;
  }).join("");
  document.querySelector(`#${id.split("-")[0]}-placeholder .split-page > script`).insertAdjacentHTML("beforebegin", `
      <div id="${id}-tab" class="split-panel sub-tab-panel">
        <div class="split-header">
          <h2>${document.querySelector(`#${id} .tab-name`)?.innerHTML || "Planters are off"}</h2>
          ${docs ? docsButton(docs) : ""}
        </div>
        ${buttons ? `<div class="log-filters split-sections" role="group" aria-label="Jump to a section">${buttons}</div>` : ""}
        ${hotbar ? `<div class="game-hotbar" role="group" aria-label="Hotbar slots"></div>` : ""}
        <div class="split-settings${untitled ? " untitled" : ""}"></div>
      </div>`);
  return document.querySelector(`#${id}-tab .split-settings`);
}
