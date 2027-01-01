// Rows shared by the AI Gathering, Sprout and mob loot token popups.

// Look-alike tokens that share one row. Saving still writes every member.
const BEAR_MORPHS = ["Black", "Brown", "Mother", "Panda", "Polar", "Science"].map((bear) => `${bear} Bear Morph`);
const TOKEN_GROUPS = {
  "Bear Morph": BEAR_MORPHS,
  "Mark": ["Honey Mark Token", "Pollen Mark Token", "Festive Mark Token"],
};
// field drops stay separate for sprouts, where their order matters per field
const LOOT_GROUP = {
  "Loot": ["Blueberry", "Coconut", "Jelly Bean", "Pineapple", "Snowflake", "Strawberry", "Sunflower Seed", "Treat"],
};

// things the model detects that aren't ability or drop tokens; never listed or collected
const NOT_TOKENS = [
  "Bloom", "Precise Mark Station", "Honey Mark Station", "Pollen Mark Station", "Festive Mark Station",
  "ComboCoconut", "Falling Star", "TennisBall",
];

// drops that aren't ability tokens, rarest first. Loot Only chases just these.
const LOOT_TOKENS = [
  "Festive Blessing Token", "Beesmas Cheer Token", "Snowflake", "Coconut", "Jelly Bean", "Sunflower Seed",
  "Pineapple", "Blueberry", "Strawberry", "Treat", "Honey Token",
];
const FIELD_LOOT_TOKENS = {
  "sunflower": "Sunflower Seed",
  "pineapple": "Pineapple",
  "strawberry": "Strawberry",
  "blue flower": "Blueberry",
  "bamboo": "Blueberry",
  "pine tree": "Blueberry",
  "stump": "Blueberry",
  "mushroom": "Strawberry",
  "rose": "Strawberry",
  "pepper": "Strawberry",
};

// the field's own drop goes last before honey, since the field spawns the most of it
function lootTokens(field) {
  const own = FIELD_LOOT_TOKENS[field];
  const tokens = LOOT_TOKENS.filter((token) => token !== own);
  if (own) tokens.splice(-1, 0, own);
  return tokens;
}

const HIVE_NAMES = { red: "Red", blue: "Blue", white: "White" };

// Backend refreshes also run for hive slot and planter updates, which must keep drafts.
async function invalidateAITokenPopups(profile) {
  const sprout = typeof sproutAITokenOwner !== "undefined" && sproutAITokenOwner;
  const gather = typeof fuzzyAITokenOwner !== "undefined" && fuzzyAITokenOwner;
  const loot = typeof mobLootOwner !== "undefined" && mobLootOwner;
  if (!sprout && !gather && !loot) return;
  // A caller without a profile may get its reply after a popup has been reopened.
  if (!profile) {
    try {
      profile = await eel.getCurrentProfile()();
    } catch (error) {
      console.error("Could not check the token settings profile:", error);
      return;
    }
  }
  if (sprout && sprout === sproutAITokenOwner && sprout.profile !== profile) closeSproutAITokenPopup();
  if (gather && gather === fuzzyAITokenOwner && gather.profile !== profile) closeFuzzyAITokenPopup(true);
  if (loot && loot === mobLootOwner && loot.profile !== profile) closeMobLootPopup();
}

async function loadAITokenSettings(owner) {
  owner.profile = await eel.getCurrentProfile()();
  const settings = await loadAllSettings();
  // Don't pair one profile's lists with another profile's name.
  if (!owner.profile || owner.profile !== (await eel.getCurrentProfile()())) {
    throw new Error("Profile changed while loading token settings");
  }
  return settings;
}

function tokenHiveList(name, hives) {
  if (name.startsWith("Duped ")) return hives.duped;
  return hives.tokens[name] || Object.keys(HIVE_NAMES);
}

function findTokenGroup(name, groups) {
  const duped = name.startsWith("Duped ");
  const base = duped ? name.slice(6) : name;
  const group = Object.keys(groups).find((key) => groups[key].includes(base));
  return group ? (duped ? `Duped ${group}` : group) : null;
}

function parseTokenList(value) {
  if (!value) return [];
  return value.split(",").map((token) => token.trim()).filter(Boolean);
}

// the preferred tokens first, then the rest of names; ignored ones are off
function orderedTokenState(names, preferred, ignored) {
  const off = new Set(ignored);
  const ordered = [...preferred, ...names].filter((token, index, all) => names.includes(token) && all.indexOf(token) === index);
  return ordered.map((name) => ({ name, enabled: !off.has(name) }));
}

// the element a dragged row should go in front of, or null to go last
function getDragAfterRowElement(container, y, rowSelector) {
  const rows = Array.from(container.querySelectorAll(rowSelector));
  return rows.reduce((closest, row) => {
    const box = row.getBoundingClientRect();
    const offset = y - box.top - box.height / 2;
    if (offset < 0 && offset > closest.offset) return { offset, element: row };
    return closest;
  }, { offset: Number.NEGATIVE_INFINITY, element: null }).element;
}

// Up, Down and dragging for the kind-ai-token-* rows inside root
function bindTokenRowMoves(root, kind) {
  const row = `.${kind}-ai-token-row`;
  $(root)
    .on("click", `.${kind}-ai-token-up`, (event) => moveTokenRow(event.currentTarget.closest(row), -1))
    .on("click", `.${kind}-ai-token-down`, (event) => moveTokenRow(event.currentTarget.closest(row), 1))
    .on("dragstart", row, (event) => event.currentTarget.classList.add("dragging"))
    .on("dragend", row, (event) => {
      event.currentTarget.classList.remove("dragging");
      updateTokenList(event.currentTarget.parentElement);
    })
    .on("dragover", `#${kind}-ai-token-list`, (event) => {
      event.preventDefault();
      const dragging = document.querySelector(`${row}.dragging`);
      if (!dragging) return;
      const after = getDragAfterRowElement(event.currentTarget, event.originalEvent.clientY, `${row}:not(.dragging):not([hidden])`);
      if (after == null) event.currentTarget.appendChild(dragging);
      else event.currentTarget.insertBefore(dragging, after);
    });
}

// state is [{name, enabled}] in priority order; a group sits where its first enabled member does
function buildTokenEntries(state, groups) {
  const entries = new Map();
  state.forEach((token, index) => {
    const group = findTokenGroup(token.name, groups);
    const label = group || token.name;
    if (!entries.has(label)) entries.set(label, { label, grouped: Boolean(group), members: [], first: index, firstOn: null });
    const entry = entries.get(label);
    entry.members.push(token);
    if (token.enabled && entry.firstOn === null) entry.firstOn = index;
  });
  return Array.from(entries.values()).sort((a, b) => (a.firstOn ?? a.first) - (b.firstOn ?? b.first));
}

async function renderTokenRows(list, kind, state, groups, color, isStale) {
  hideTokenGroup();
  const tokenHives = await eel.getTokenHiveColors()();
  if (isStale?.()) return false;
  const entries = buildTokenEntries(state, groups);
  list.innerHTML = entries.map((entry) => {
    const hives = Object.keys(HIVE_NAMES).filter((hive) =>
      entry.members.some((token) => tokenHiveList(token.name, tokenHives).includes(hive)));
    return `
      <div class="${kind}-ai-token-row token-row" data-hives="${hives.join(" ")}" draggable="true">
        <label>
          <span class="token-handle" title="Drag to reorder">⋮⋮</span>
          <span class="token-rank"></span>
          <input type="checkbox" class="${kind}-ai-token-enabled">
          ${entry.grouped
            ? `<span class="token-group-icon" tabindex="0" aria-label="${entry.members.map((token) => token.name).join(", ")}">${tokenIcon(entry.members[0].name)}</span>`
            : tokenIcon(entry.members[0].name)}
          <span class="token-name">${entry.label}</span>
          ${entry.grouped ? `<span class="token-kinds">${entry.members.length} kinds</span>` : ""}
          ${(hives.length < Object.keys(HIVE_NAMES).length ? hives : []).map((hive) => `<span class="token-hive" data-hive="${hive}">${HIVE_NAMES[hive]}</span>`).join("")}
        </label>
        <div class="token-moves">
          <button type="button" class="${kind}-ai-token-up token-up token-move">Up</button>
          <button type="button" class="${kind}-ai-token-down token-down token-move">Down</button>
        </div>
      </div>`;
  }).join("");
  list.querySelectorAll(".token-row").forEach((row, index) => {
    row.tokenMembers = entries[index].members.map((token) => ({ ...token }));
    showTokenRowState(row);
  });
  showTokenHive(list, color);
  return true;
}

function showTokenRowState(row) {
  const box = row.querySelector("input[type='checkbox']");
  const on = row.tokenMembers.filter((token) => token.enabled).length;
  box.checked = on === row.tokenMembers.length;
  box.indeterminate = on > 0 && on < row.tokenMembers.length;
  row.classList.toggle("off", on === 0);
}

function setTokenRow(row, enabled) {
  row.tokenMembers.forEach((token) => { token.enabled = enabled; });
  showTokenRowState(row);
}

// every token in row order, including rows the hive color hides
function readTokenRows(list) {
  return Array.from(list.querySelectorAll(".token-row")).flatMap((row) => row.tokenMembers);
}

function showTokenHive(list, color) {
  const hive = HIVE_NAMES[color] ? color : "all";
  list.dataset.hive = hive;
  list.querySelectorAll(".token-row").forEach((row) => {
    const hives = row.dataset.hives;
    row.hidden = (hive !== "all" && !hives.split(" ").includes(hive))
      || row.tokenMembers.every((token) => list.hiddenTokens?.includes(token.name));
  });
  const dialog = list.closest(".token-dialog");
  dialog.querySelectorAll(".token-colors button").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.hive === hive));
  });
  const note = dialog.querySelector(".token-color-note"); // only popups with hive colours have one
  if (note) note.hidden = hive === "all";
  updateTokenList(list);
}

function updateTokenList(list) {
  if (!list) return;
  const rows = Array.from(list.querySelectorAll(".token-row")).filter((row) => !row.hidden);
  rows.forEach((row, index) => {
    row.querySelector(".token-rank").textContent = index + 1;
    row.querySelector(".token-up").disabled = index === 0;
    row.querySelector(".token-down").disabled = index === rows.length - 1;
  });
  const count = list.closest(".token-dialog")?.querySelector(".profiles-count");
  if (count) count.textContent = `${rows.filter((row) => !row.classList.contains("off")).length} of ${rows.length} on`;
}

// step is -1 for up and 1 for down, skipping hidden rows
function moveTokenRow(row, step) {
  let other = row;
  do {
    other = step < 0 ? other.previousElementSibling : other.nextElementSibling;
  } while (other?.hidden);
  if (!other) return;
  other[step < 0 ? "before" : "after"](row);
  updateTokenList(row.parentElement);
}

// hovering a group's icon lists what is in it
function hideTokenGroup() {
  document.querySelector(".token-popover")?.remove();
}

function showTokenGroup(icon) {
  hideTokenGroup();
  const popover = document.createElement("div");
  popover.className = "token-popover poppins-regular";
  popover.innerHTML = icon.closest(".token-row").tokenMembers.map((token) =>
    `<span>${tokenIcon(token.name)}${token.name}</span>`).join("");
  document.body.append(popover);
  const anchor = icon.getBoundingClientRect();
  const below = anchor.bottom + 6;
  const fits = below + popover.offsetHeight <= window.innerHeight - 8;
  const left = Math.max(8, Math.min(anchor.left, window.innerWidth - popover.offsetWidth - 8));
  const top = fits ? below : Math.max(8, anchor.top - popover.offsetHeight - 6);
  popover.style.left = `${left}px`;
  popover.style.top = `${top}px`;
}

for (const [show, hide] of [["mouseover", "mouseout"], ["focusin", "focusout"]]) {
  document.addEventListener(show, (event) => {
    const icon = event.target.closest?.(".token-group-icon");
    if (icon && !icon.contains(event.relatedTarget)) showTokenGroup(icon);
  });
  document.addEventListener(hide, (event) => {
    const icon = event.target.closest?.(".token-group-icon");
    if (icon && !icon.contains(event.relatedTarget)) hideTokenGroup();
  });
}
document.addEventListener("scroll", hideTokenGroup, true);
document.addEventListener("click", hideTokenGroup);

document.addEventListener("change", (event) => {
  const list = event.target.closest?.(".token-list");
  const row = event.target.closest?.(".token-row");
  if (!list || !row || !event.target.matches?.("input[type='checkbox']")) return;
  setTokenRow(row, event.target.checked);
  updateTokenList(list);
});

document.addEventListener("click", (event) => {
  const button = event.target.closest?.(".token-colors button");
  if (!button) return;
  const list = button.closest(".token-dialog").querySelector(".token-list");
  // AI Gathering swaps in that colour's own order, sprouts only filter
  if (list.switchHive) list.switchHive(button.dataset.hive);
  else showTokenHive(list, button.dataset.hive);
});
