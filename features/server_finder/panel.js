// The Server Finder page in Tools. The list comes from entry.py, which has already checked every field of it.
(() => {
const act = (name, ...args) => eel.featureAction("server_finder", name, ...args)();
const element = (name) => document.getElementById(`server-finder-${name}`);

const FINDER_PAGE_SIZE = 25;
const serverFinder = { servers: [], version: null, started: false, starting: false, joining: false, open: "", shown: FINDER_PAGE_SIZE, busy: true, prefs: { hive_color: "any", bees: 0, level: 0, gear: {} }, profile: null, loading: false, error: "", message: "", filterKey: null };

function finderElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

const FINDER_SPRINKLERS = ["Basic Sprinkler", "Silver Soakers", "Golden Gushers", "Diamond Drenchers", "Supreme Saturator"];
const FINDER_BEE_KINDS = ["buoyant", "tadpole", "fuzzy"];

function finderGearInputs() {
  return ["sprinkler", "ssa", "passive-1", "passive-2", "windy",
    ...FINDER_BEE_KINDS.flatMap((kind) => [kind, `${kind}-gifted`])];
}

// blank, or 0 for bees and level, means the player hasn't said
function finderProfile() {
  const value = (id) => document.getElementById(id).value;
  const gear = serverFinder.prefs.gear || {};
  const amount = (name) => (gear[name] === undefined ? null : Number(gear[name]));
  const bees = {};
  for (const kind of FINDER_BEE_KINDS) bees[kind] = { count: amount(kind), gifted: amount(`${kind}-gifted`) };
  bees.windy = { count: amount("windy"), gifted: null };
  return {
    color: value("server-finder-color") === "any" ? "" : value("server-finder-color"),
    bees: Number(value("server-finder-my-bees")) || null,
    level: Number(value("server-finder-my-level")) || null,
    sprinkler: amount("sprinkler"),
    ssa: gear.ssa || "",
    passives: [gear["passive-1"], gear["passive-2"]].filter(Boolean),
    beeCounts: bees,
  };
}

// colour, bees and level alone already work as filters, so they don't turn the labels on
function finderProfileIsSet(profile) {
  return !!(profile.sprinkler || profile.ssa || profile.passives.length ||
    Object.values(profile.beeCounts).some((bee) => bee.count !== null || bee.gifted !== null));
}

// what the player lacks for a server, and what can't be checked from their profile
function finderCheck(server, profile) {
  const missing = [];
  const unknown = [];
  const atLeast = (have, need, what) => {
    if (!need) return;
    if (have === null) unknown.push(what);
    else if (have < need) missing.push(what);
  };
  if (server.hiveColor !== "Any") {
    if (!profile.color) unknown.push(`${server.hiveColor} hive`);
    else if (profile.color !== server.hiveColor) missing.push(`${server.hiveColor} hive`);
  }
  atLeast(profile.level, server.level, `level ${server.level}`);
  atLeast(profile.bees, server.bees, `${server.bees} bees`);
  if (server.sprinkler) {
    const rank = FINDER_SPRINKLERS.indexOf(server.sprinkler.replace(/^The /, "")) + 1;
    if (!rank) unknown.push(server.sprinkler);
    else atLeast(profile.sprinkler, rank, server.sprinkler.replace(/^The /, ""));
  }
  if (server.ssa && profile.ssa !== "yes") (profile.ssa ? missing : unknown).push("Supreme Star Amulet");
  if (server.passive && !profile.passives.includes(server.passive)) {
    (profile.passives.length || profile.ssa === "no" ? missing : unknown).push(server.passive);
  }
  for (const rule of server.beeRules) {
    const name = rule.name.replace(/ Bee$/, "");
    const have = profile.beeCounts[name.toLowerCase()] || { count: null, gifted: null };
    if (rule.banned) {
      if (have.count === null) unknown.push(`no ${name}`);
      else if (have.count > 0) missing.push(`no ${name}`);
    } else {
      atLeast(have.count, rule.count, `${rule.count} ${name}`);
      atLeast(have.gifted, rule.gifted, `${rule.gifted} gifted ${name}`);
    }
  }
  for (const [kind, need] of Object.entries(server.giftedRules)) {
    const name = kind[0].toUpperCase() + kind.slice(1);
    atLeast(profile.beeCounts[kind].gifted, need, `${need} gifted ${name}`);
  }
  return { missing: [...new Set(missing)], unknown: [...new Set(unknown)] };
}

function finderVerdict({ missing, unknown }) {
  const more = (items) => (items.length > 1 ? ` +${items.length - 1}` : "");
  if (missing.length) return { kind: "missing", text: `Needs ${missing[0]}${more(missing)}` };
  if (unknown.length) return { kind: "unknown", text: `Check ${unknown[0]}${more(unknown)}` };
  return { kind: "qualify", text: "You qualify" };
}

function finderMatches() {
  const value = (id) => document.getElementById(id).value;
  const color = value("server-finder-color");
  const field = value("server-finder-field");
  const region = value("server-finder-region");
  const bees = Number(value("server-finder-my-bees"));
  const level = Number(value("server-finder-my-level"));
  const profile = finderProfile();
  const hasProfile = finderProfileIsSet(profile);
  const qualifyOnly = hasProfile && document.getElementById("server-finder-qualify").checked;
  const rank = (server) => ({ qualify: 0, unknown: 1, missing: 2 })[finderVerdict(finderCheck(server, profile)).kind];
  const noSsa = document.getElementById("server-finder-no-ssa").checked;
  return serverFinder.servers
    .filter((server) =>
      (color === "any" || server.hiveColor === color || server.hiveColor === "Any") &&
      (!field || server.field === field) &&
      (!region || server.region === region) &&
      (!bees || server.bees <= bees) &&
      (!level || server.level <= level) &&
      (!qualifyOnly || !finderCheck(server, profile).missing.length) &&
      (!noSsa || !server.ssa) &&
      // a full server can't be joined, so it is only listed while it is the one open
      (server.hives !== 0 || server.id === serverFinder.open))
    .sort((a, b) => (hasProfile ? rank(a) - rank(b) : 0) || (b.hives ?? -1) - (a.hives ?? -1) || b.updated.localeCompare(a.updated));
}

function finderNeeds(server) {
  const needs = [];
  if (server.level) needs.push(`level ${server.level}+`);
  if (server.bees) needs.push(`${server.bees}+ bees`);
  return needs.length ? needs.join(", ") : "no minimum";
}

function finderLinkKeys() {
  return ["private_server_link", "fallback_private_server_link_1", "fallback_private_server_link_2", "fallback_private_server_link_3"];
}

function finderDetails(server) {
  const panel = finderElement("div", "server-finder-details");
  const facts = document.createElement("dl");
  const gear = [server.sprinkler, server.ssa ? (server.passive ? `SSA with ${server.passive}` : "Supreme Star Amulet") : server.passive];
  for (const [label, items] of [
    ["Needs", gear],
    ["Bees", server.requiredBees],
    ["You must", server.requiredTasks],
    ["You may", server.allowedTasks],
    ["Server has", server.has],
    ["Restarts", [server.restartsEveryHours ? `every ${server.restartsEveryHours} hours` : ""]],
  ]) {
    const text = items.filter(Boolean).join(", ");
    if (text) facts.append(finderElement("dt", "", label), finderElement("dd", "", text));
  }
  const profile = finderProfile();
  if (finderProfileIsSet(profile)) {
    const { missing, unknown } = finderCheck(server, profile);
    for (const [label, items] of [["You're missing", missing], ["Not checked", unknown]]) {
      if (items.length) facts.append(finderElement("dt", "", label), finderElement("dd", "", items.join(", ")));
    }
  }
  panel.append(facts);
  if (server.notes) panel.append(finderElement("p", "server-finder-notes", server.notes));

  const links = finderLinkKeys().map((key) => cachedSettings[key] || "");
  const actions = finderElement("div", "server-finder-actions");
  const button = (text, className, onClick, disabled = false) => {
    const element = finderElement("button", className, text);
    element.type = "button";
    element.disabled = disabled;
    element.addEventListener("click", onClick);
    actions.append(element);
  };
  const isMain = links[0] === server.link;
  const isBackup = links.slice(1).includes(server.link);
  button(isMain ? "In use" : "Use this server", "purple-button", () => useFinderServer(server), isMain);
  if (!isMain) {
    button(isBackup ? "Saved as backup" : "Add as backup", "bar-button", () => backUpFinderServer(server), isBackup);
  }
  const cannotJoin = server.hives === 0;
  button(cannotJoin ? "Server full" : "Join now", "bar-button", () => joinFinderServer(server),
    serverFinder.busy || serverFinder.joining || cannotJoin);
  button("Report on the website", "server-finder-link", () => act("openPage", server.id));
  panel.append(actions);
  if (serverFinder.message) {
    const message = finderElement("p", "server-finder-message", serverFinder.message);
    message.setAttribute("role", "status");
    panel.append(message);
  }
  return panel;
}

function finderFilterKey() {
  return ["server-finder-color", "server-finder-field", "server-finder-region",
    "server-finder-my-bees", "server-finder-my-level", "server-finder-no-ssa", "server-finder-qualify"].map((id) => {
      const element = document.getElementById(id);
      return element ? (element.type === "checkbox" ? element.checked : element.value) : "";
    }).concat(JSON.stringify(serverFinder.prefs.gear || {})).join("\u001f");
}

function renderServerFinder() {
  const list = document.getElementById("server-finder-list");
  if (!list) return;
  const filterKey = finderFilterKey();
  if (serverFinder.filterKey !== null && serverFinder.filterKey !== filterKey) serverFinder.shown = FINDER_PAGE_SIZE;
  serverFinder.filterKey = filterKey;
  const matches = finderMatches();
  const profile = finderProfile();
  const hasProfile = finderProfileIsSet(profile);
  list.classList.toggle("with-verdict", hasProfile);
  document.getElementById("server-finder-qualify-label").style.display = hasProfile ? "" : "none";
  const rows = matches.slice(0, serverFinder.shown).map((server) => {
    const row = document.createElement("li");
    const summary = finderElement("button", "server-finder-row");
    const open = server.id === serverFinder.open;
    summary.type = "button";
    summary.dataset.serverId = server.id;
    summary.setAttribute("aria-expanded", String(open));
    summary.append(
      finderElement("span", "", server.field === "Any" ? "Any field" : server.field),
      finderElement("span", "", server.hiveColor === "Any" ? "Any hive" : `${server.hiveColor} hive`),
      finderElement("span", "", server.region),
      finderElement("span", "", finderNeeds(server)),
      finderElement("span", "server-detail", server.hives === null ? "" : `${server.hives} of 6 hives open`),
    );
    if (hasProfile) {
      const { kind, text } = finderVerdict(finderCheck(server, profile));
      summary.lastChild.before(finderElement("span", `server-finder-verdict ${kind}`, text));
    }
    summary.addEventListener("click", () => toggleFinderServer(server.id));
    row.append(summary);
    if (open) row.append(finderDetails(server));
    return row;
  });
  // rebuilding the list would drop keyboard focus, so put it back on the same row
  const focused = list.contains(document.activeElement)
    ? document.activeElement.closest("li")?.firstChild.dataset.serverId
    : "";
  list.replaceChildren(...rows);
  if (focused) list.querySelector(`[data-server-id="${focused}"]`)?.focus();

  document.getElementById("server-finder-more").style.display = matches.length > serverFinder.shown ? "" : "none";
  document.getElementById("server-finder-refresh").disabled = serverFinder.loading;
  let status = `${matches.length} of ${serverFinder.servers.length} servers`;
  if (serverFinder.loading && !serverFinder.servers.length) status = "Loading servers";
  else if (serverFinder.error) status = `${serverFinder.error}. Your saved link hasn't changed.`;
  else if (!serverFinder.servers.length) status = "No servers are listed right now.";
  else if (!matches.length) status = "No servers match these filters.";
  const element = document.getElementById("server-finder-status");
  if (element.textContent !== status) element.textContent = status;
}

function fillFinderOptions(id, values) {
  const select = document.getElementById(id);
  const chosen = select.value;
  const options = [...new Set(values)].filter((value) => value && value !== "Any").sort();
  select.replaceChildren(new Option("Any", ""), ...options.map((value) => new Option(value, value)));
  select.value = options.includes(chosen) ? chosen : "";
}

function applyFinderState(state) {
  let changed = state.busy !== serverFinder.busy || state.loading !== serverFinder.loading || state.error !== serverFinder.error;
  Object.assign(serverFinder, { busy: state.busy, loading: state.loading, error: state.error, version: state.version });
  if (state.servers) {
    serverFinder.servers = state.servers;
    fillFinderOptions("server-finder-field", state.servers.map((server) => server.field));
    fillFinderOptions("server-finder-region", state.servers.map((server) => server.region));
    changed = true;
  }
  if (changed || finderFilterKey() !== serverFinder.filterKey) renderServerFinder();
}

function showFinderPrefs({ profile, settings }) {
  serverFinder.profile = profile;
  serverFinder.prefs = settings;
  element("color").value = settings.hive_color;
  element("my-bees").value = settings.bees;
  element("my-level").value = settings.level;
  renderServerFinder();
}

async function saveFinderPrefs(changes) {
  try {
    showFinderPrefs(await act("save", changes, serverFinder.profile));
    return true;
  } catch (error) {
    alert(`Server Finder settings were not saved: ${error?.errorText || error}`);
    showFinderPrefs(await act("load"));
    return false;
  }
}

function limitNumber(input) {
  return Math.min(Number(input.max), Math.max(0, parseInt(input.value, 10) || 0));
}

function saveFinderFilters() {
  serverFinder.shown = FINDER_PAGE_SIZE;
  return saveFinderPrefs({ hive_color: element("color").value, bees: limitNumber(element("my-bees")), level: limitNumber(element("my-level")) });
}

function openFinderProfile() {
  const { hive_color, bees, level, gear } = serverFinder.prefs;
  for (const name of finderGearInputs()) element(name).value = gear[name] ?? "";
  element("profile-color").value = hive_color;
  element("profile-bees").value = bees || "";
  element("profile-level").value = level || "";
  element("profile").style.display = "flex";
  element("profile-color").focus();
}

function closeFinderProfile() {
  element("profile").style.display = "none";
  element("open-profile").focus();
}

async function saveFinderProfile() {
  const read = (input) => (input.type === "number" && input.value !== "" ? limitNumber(input) : input.value);
  const gear = Object.fromEntries(finderGearInputs().map((name) => [name, read(element(name))]).filter(([, value]) => value !== ""));
  if (await saveFinderPrefs({
    hive_color: element("profile-color").value,
    bees: limitNumber(element("profile-bees")),
    level: limitNumber(element("profile-level")),
    gear,
  })) closeFinderProfile();
}

// asked every second while the page is on screen
async function refreshServerFinderStatus() {
  if (serverFinder.starting) return;
  serverFinder.starting = true;
  try {
    if (!serverFinder.started) {
      await loadAllSettings();
      await act("refresh");
      serverFinder.started = true;
    }
    const state = await act("state", serverFinder.version);
    if (state.profile !== serverFinder.profile) {
      await loadAllSettings();
      showFinderPrefs(await act("load"));
    }
    applyFinderState(state);
  } catch (error) {
    console.error("Failed to read Server Finder status:", error);
  } finally {
    serverFinder.starting = false;
  }
}

async function refreshServerFinder() {
  await act("refresh");
  await refreshServerFinderStatus();
}

function showMoreFinderServers() {
  serverFinder.shown += FINDER_PAGE_SIZE;
  renderServerFinder();
}

async function toggleFinderServer(serverId) {
  serverFinder.open = serverFinder.open === serverId ? "" : serverId;
  serverFinder.message = "";
  await loadAllSettings();
  renderServerFinder();
}

async function saveFinderLink(key, link, message) {
  if (!(await saveSettingValue("general", key, link))) return;
  loadInputs({ [key]: link });
  await loadAllSettings();
  serverFinder.message = message;
  renderServerFinder();
}

async function useFinderServer(server) {
  await loadAllSettings();
  if (cachedSettings.private_server_link && !confirm("Replace your current private server link with this one?")) return;
  await saveFinderLink("private_server_link", server.link, "Saved. The macro rejoins this server from now on.");
}

async function backUpFinderServer(server) {
  await loadAllSettings();
  const key = finderLinkKeys().slice(1).find((name) => !cachedSettings[name]);
  if (!key) {
    serverFinder.message = "All three backup slots are full. Clear one in Config.";
    renderServerFinder();
    return;
  }
  await saveFinderLink(key, server.link, "Added to your backup servers.");
}

async function joinFinderServer(server) {
  if (serverFinder.joining) return;
  serverFinder.joining = true;
  serverFinder.message = "";
  renderServerFinder();
  try {
    const result = await act("join", server.id);
    serverFinder.message = result?.message || (result?.ok ? "" : "Could not open Roblox.");
  } catch (error) {
    serverFinder.message = String(error?.errorText || error);
  } finally {
    serverFinder.joining = false;
    renderServerFinder();
  }
}

window.fuzzyFeatures = window.fuzzyFeatures || {};
window.fuzzyFeatures.server_finder = (html) => {
  const serverHop = document.getElementById("tools-server-hop");
  if (!serverHop || document.getElementById("tools-server-finder")) return;
  serverHop.insertAdjacentHTML("afterend", `
    <button type="button" id="tools-server-finder" class="tools-tab-item split-card" title="Server Finder" aria-label="Server Finder">
      <img class="item-icon" src="assets/icons/whirligig.png" alt="" draggable="false">
      <div class="split-card-text split-wide"><span class="tab-name">Server Finder</span><small>Shared private servers</small></div>
    </button>`);
  document.getElementById("tools-server-hop-tab").insertAdjacentHTML("afterend", html);
  document.body.append(element("profile")); // over the whole window, like the other dialogs

  for (const name of ["color", "my-bees", "my-level"]) element(name).addEventListener("change", saveFinderFilters);
  for (const name of ["field", "region", "no-ssa", "qualify"]) element(name).addEventListener("change", renderServerFinder);
  element("refresh").addEventListener("click", refreshServerFinder);
  element("more").addEventListener("click", showMoreFinderServers);
  element("website").addEventListener("click", () => act("openPage"));
  element("open-profile").addEventListener("click", openFinderProfile);
  element("profile-cancel").addEventListener("click", closeFinderProfile);
  element("profile-save").addEventListener("click", saveFinderProfile);
  element("profile").addEventListener("click", (event) => {
    if (event.target === element("profile")) closeFinderProfile();
  });
  element("profile").addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeFinderProfile();
  });

  const refreshWhileShown = () => {
    if (document.getElementById("tools-server-finder-tab").offsetParent) refreshServerFinderStatus();
  };
  document.getElementById("tools-server-finder").addEventListener("click", () => setTimeout(refreshWhileShown));
  setInterval(refreshWhileShown, 1000);
};
})();
