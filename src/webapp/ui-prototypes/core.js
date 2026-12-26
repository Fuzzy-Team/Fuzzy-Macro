// PROTOTYPE, throwaway. Shared sample data, state and controls for designs 2-6.
// Field names, options, cooldowns and artwork are the app's own; run times and logs are made up.
const A = "../assets/items/";
const THEMES = {
  Fuzzy: ["#ab8062", "#cd9975", "#121212"], Mythic: ["#9d8ec3", "#b4a6d6", "#121212"], "Gifted Fuzzy": ["#efda98", "#f4e3b2", "#121212"],
  Buoyant: ["#3fc1c3", "#5bd0d2", "#121212"], Commander: ["#5ad172", "#78dd8c", "#121212"], "Basic Bee": ["#ffc800", "#ffd640", "#121212"],
};
function applyTheme(name) {
  const [a, b, c] = THEMES[name] || THEMES.Fuzzy, s = document.documentElement.style;
  s.setProperty("--ac", a); s.setProperty("--ac2", b); s.setProperty("--onac", c);
  s.setProperty("--acr", [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16)).join(","));
}
const Q = new URLSearchParams(location.search);
applyTheme(Q.get("theme"));
addEventListener("message", (e) => e.data && e.data.theme && applyTheme(e.data.theme));

// name, stamp artwork, tint for the field
const FIELDS = {
  "Pine Tree": ["pinetree", "#2f7d57"], Rose: ["rose", "#a83a3f"], Bamboo: ["bamboo", "#3f8f6d"], Sunflower: ["sunflower", "#b8962b"], Dandelion: ["dandelion", "#8b9198"],
  Mushroom: ["mushroom", "#a8483f"], "Blue Flower": ["blueflower", "#3767b5"], Clover: ["clover", "#3b9468"], Strawberry: ["strawberry_field", "#b04049"], Spider: ["spider_field", "#7d838b"],
  Pineapple: ["pineapple_field", "#b98a2c"], Stump: ["stump", "#80573a"], Cactus: ["cactus", "#6d9630"], Pumpkin: ["pumpkin", "#b9702c"], "Mountain Top": ["mountain", "#66788f"], Pepper: ["pepper", "#b14a35"], Coconut: ["coconut_field", "#7a5a3d"],
};
const CATS = {
  gather: ["Gather", "gather", "#5f9f6e"], collect: ["Collect", "collect", "#c0913a"], kill: ["Kill", "kill", "#bd5a52"],
  boost: ["Boost", "boost", "#4f84c4"], planters: ["Planters", "planters", "#8d74b8"], quests: ["Quests", "quests", "#4c9a9a"],
};
const PATTERNS = ["CornerXe_lol", "CornerXSnake", "Fork", "Lines", "Bowl", "Slimline", "AI Gathering"];
const field = (name, o = {}) => ({ name, pattern: "CornerXe_lol", size: "M", width: 5, mins: 15, bag: 95, ret: "Walk", start: "Center", dist: 1, turn: "None", turns: 1, shift: true, drift: true, lr: false, fb: false, goo: false, ...o });

const T = (id, cat, name, img, every, on, desc, extra = {}) => ({ id, cat, name, img, every, on, desc, ...extra });
const S = {
  mode: "Normal", running: Q.has("run"), at: 0, sec: 372, sel: Q.get("sel") || "g0", cat: Q.get("cat") || "gather", q: "", open: "", logs: false,
  tasks: [
    T("g0", "gather", "Pine Tree", "pinetree", "", true, "", { g: field("Pine Tree") }),
    T("wealth", "collect", "Wealth Clock", "wealth_clock", "1 h", true, "Collects the wealth clock.", { left: "Ready" }),
    T("bug1", "kill", "Ladybugs", "ladybug", "5 min", true, "Kills and loots ladybugs.", { left: "Ready", mob: true, cut: 1 }),
    T("bug2", "kill", "Rhino Beetles", "rhino", "5 min", true, "Kills and loots rhino beetles.", { left: "3 min", mob: true, cut: 1 }),
    T("g1", "gather", "Rose", "rose", "", true, "", { g: field("Rose", { pattern: "Fork", size: "L", mins: 20, start: "Top" }) }),
    T("planters", "planters", "Planters", "planter", "", true, "Plants, waits and harvests on its own.", { left: "35 min", cut: 1 }),
    T("blueb", "collect", "Blueberry Dispenser", "blueberry_dispenser", "4 h", true, "Collects the blueberry dispenser in the blue HQ.", { left: "1 h 12 min" }),
    T("royal", "collect", "Royal Jelly Dispenser", "royal_jelly_dispenser", "22 h", true, "Collects the free royal jelly dispenser in the star hall.", { left: "9 h" }),
    T("polar", "quests", "Polar Bear", "polar_bear", "", true, "Takes and finishes Polar Bear quests.", { left: "2 of 4 done", cut: 1 }),
    T("mondo", "kill", "Mondo Chick", "mondo", "1 h", true, "Goes shortly before the hour, when Mondo spawns.", { left: "22 min" }),
    T("king", "kill", "King Beetle", "king_beetle", "24 h", true, "Kills King Beetle. Depends on your hive level and attack.", { left: "16 h", cut: 1 }),
    T("g2", "gather", "Bamboo", "bamboo", "", true, "", { g: field("Bamboo", { pattern: "AI Gathering", mins: 10 }) }),
    T("blueboost", "boost", "Blue Booster", "bluefieldbooster_appearance", "45 min", true, "Uses the blue field booster.", { left: "Ready" }),
    T("honeybee", "quests", "Honey Bee", "honeybee", "", true, "Takes and finishes Honey Bee quests.", { left: "1 of 3 done", cut: 1 }),
    T("strawb", "collect", "Strawberry Dispenser", "strawberry_dispenser", "4 h", false, "Collects the strawberry dispenser in the red HQ."),
    T("glue", "collect", "Glue Dispenser", "glue_dispenser", "22 h", false, "Collects the glue dispenser in Gummy Bear's lair."),
    T("treat", "collect", "Treat Dispenser", "treat_dispenser", "1 h", false, "Collects the treat dispenser in front of the pro shop."),
    T("honeyd", "collect", "Honey Dispenser", "honey_dispenser", "1 h", false, "Collects the honey dispenser near your hive."),
    T("ant", "collect", "Ant Pass Dispenser", "ant_pass_dispenser", "2 h", false, "Collects the free ant pass."),
    T("printer", "collect", "Sticker Printer", "stickerprinter", "1 h", false, "Prints stickers at Mountain Top.", { cut: 1 }),
    T("spider", "kill", "Spider", "spider", "30 min", false, "Kills and loots the spider.", { mob: true, cut: 1 }),
    T("mantis", "kill", "Mantises", "mantis", "20 min", false, "Kills and loots mantises.", { mob: true, cut: 1 }),
    T("scorpion", "kill", "Scorpions", "scorpion", "20 min", false, "Kills and loots scorpions.", { mob: true, cut: 1 }),
    T("werewolf", "kill", "Werewolf", "werewolf", "1 h", false, "Kills and loots the werewolf.", { mob: true, cut: 1 }),
    T("tunnel", "kill", "Tunnel Bear", "tunnelbear", "48 h", false, "Kills Tunnel Bear. Depends on your hive level and attack."),
    T("crab", "kill", "Coconut Crab", "coconut_crab", "36 h", false, "Kills Coconut Crab. Depends on your hive level and attack.", { cut: 1 }),
    T("vic", "kill", "Stinger Hunt", "stinger", "", false, "Hunts Vicious Bee when it is night.", { cut: 1 }),
    T("redboost", "boost", "Red Booster", "redfieldbooster", "45 min", false, "Uses the red field booster."),
    T("mountboost", "boost", "Mountain Booster", "fieldbooster", "45 min", false, "Uses the mountain top booster."),
    T("brown", "quests", "Brown Bear", "brown_bear", "", false, "Takes and finishes Brown Bear quests.", { cut: 1 }),
    T("black", "quests", "Black Bear", "black_bear", "", false, "Takes and finishes Black Bear quests.", { cut: 1 }),
    T("bucko", "quests", "Bucko Bee", "bucko_bee", "", false, "Takes and finishes Bucko Bee quests.", { cut: 1 }),
    T("riley", "quests", "Riley Bee", "riley_bee", "", false, "Takes and finishes Riley Bee quests.", { cut: 1 }),
  ],
  planters: [["hydroponic", "Rose", "1 h 29 min", 62], ["petal", "Pine Tree", "2 h 31 min", 38], ["tacky", "Clover", "35 min", 91]],
  log: [["14:02", "Started"], ["14:02", "Claimed hive slot 3"], ["14:03", "Collected Wealth Clock"], ["14:04", "Gathering in Pine Tree"], ["14:19", "Left Pine Tree: 15 minutes reached"], ["14:20", "Converting at the hive"], ["14:22", "Killed Ladybug in Clover"], ["14:23", "Planted Hydroponic Planter in Rose"], ["14:24", "Gathering in Pine Tree"]],
};
S.tasks.forEach((t) => { if (t.mob) { t.loot = true; t.gap = 0; } });
const byId = (id) => S.tasks.find((t) => t.id === id);
const on = () => S.tasks.filter((t) => t.on);
const inCat = (c) => S.tasks.filter((t) => t.cat === c);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

const P = {
  play: '<path d="M7 4.5v15l12-7.5z" fill="currentColor" stroke="none"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>', pause: '<path d="M8 5v14M16 5v14" stroke-width="4"/>',
  down: '<path d="m6 9 6 6 6-6"/>', right: '<path d="m9 6 6 6-6 6"/>', plus: '<path d="M12 5v14M5 12h14"/>', minus: '<path d="M5 12h14"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>', gear: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>', grip: '<path d="M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01" stroke-width="3"/>',
  log: '<path d="M5 6h14M5 12h14M5 18h9"/>', report: '<path d="M5 20V10M12 20V4M19 20v-7"/>', home: '<path d="M4 11 12 4l8 7v9h-5v-6H9v6H4z"/>', wrench: '<path d="M15 4a5 5 0 0 0-5 6l-6 6 4 4 6-6a5 5 0 0 0 6-6l-3 3-3-1-1-3z"/>', check: '<path d="m5 12 5 5 9-10"/>',
  walk: '<path d="M5 19c4 0 3-7 7-7s3-7 7-7"/><circle cx="5" cy="19" r="1.5"/><circle cx="19" cy="5" r="1.5"/>', pin: '<path d="M12 21s7-6 7-11a7 7 0 0 0-14 0c0 5 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>', path: '<path d="M4 5h16v5H4v5h16v5H4"/>', clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>', hive: '<path d="M12 3 4 7.500v9L12 21l8-4.500v-9z"/>', cam: '<path d="M4 8h11v9H4zM15 11l5-3v9l-5-3"/>',
};
const ic = (n, s = 18) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[n]}</svg>`;
const DARK = ["ladybug", "rhino", "tunnelbear", "black_bear", "werewolf"]; // black artwork that needs a light tile
const side = (n, s = 18) => `<img src="../assets/sidebar/${n}.png" width="${s}" height="${s}" style="object-fit:contain" alt="">`;
const art = (t, s) => `<img class="art${DARK.includes(t.img) ? " lit" : t.g || t.cut ? " cutout" : ""}" src="${A}${t.img}.png" width="${s}" height="${s}" alt="">`;
const stamp = (f, s) => `<img class="art cutout" src="${A}${FIELDS[f][0]}.png" width="${s}" height="${s}" alt="">`;
const planterImg = (p, s) => `<img src="../assets/icons/${p}_planter.png" width="${s}" height="${s}" style="object-fit:contain" alt="">`;

// Controls write to "taskId.key" (or "taskId.g.key" for a field's gather settings).
const get = (p) => { const k = p.split("."); let o = k[0] === "S" ? S : byId(k[0]); for (const x of k.slice(1)) o = o[x]; return o; };
const put = (p, v) => { const k = p.split("."); let o = k[0] === "S" ? S : byId(k[0]); for (const x of k.slice(1, -1)) o = o[x]; o[k[k.length - 1]] = v; const t = byId(k[0]); if (t && p.endsWith("g.name")) { t.name = v; t.img = FIELDS[v][0]; } };
const sw = (p, label) => `<button class="sw" role="switch" aria-checked="${!!get(p)}" aria-label="${esc(label)}" data-sw="${p}"><i></i></button>`;
const seg = (p, opts, label) => `<div class="seg" role="group" aria-label="${esc(label)}">${opts.map((o) => `<button data-set="${p}" data-v="${o}" aria-pressed="${get(p) === o}">${o}</button>`).join("")}</div>`;
const step = (p, min, max, by, unit, label) => `<div class="step"><button data-step="${p}" data-by="${-by}" data-min="${min}" data-max="${max}" aria-label="Less">${ic("minus", 13)}</button><label><input data-num="${p}" data-min="${min}" data-max="${max}" value="${get(p)}" inputmode="numeric" aria-label="${esc(label)}">${unit ? `<span class="dim">${unit}</span>` : ""}</label><button data-step="${p}" data-by="${by}" data-min="${min}" data-max="${max}" aria-label="More">${ic("plus", 13)}</button></div>`;
const sel = (p, list, label) => { const v = get(p); return `<button class="sel" data-sel="${p}" data-list="${list}" aria-haspopup="listbox" aria-label="${esc(label)}">${list === "fields" ? stamp(v, 20) : ""}<span class="cut">${v}</span>${ic("down", 14)}</button>`; };
const LISTS = { fields: Object.keys(FIELDS), patterns: PATTERNS, starts: ["Center", "Top", "Upper Right", "Right", "Lower Right", "Bottom", "Lower Left", "Left", "Upper Left"], modes: ["Normal", "Alt", "Field", "Quest", "Bug Run", "Boost", "Resources", "Vic Hop"] };
const fld = (label, html, cls = "") => `<div class="fld ${cls}"><span>${label}</span>${html}</div>`;
const swr = (p, label) => `<div class="swrow" data-sw="${p}">${sw(p, label)}<span>${label}</span></div>`;

const C = { // one place for each gather control, so every design offers the same settings
  field: (id) => sel(`${id}.g.name`, "fields", "Field"), pattern: (id) => sel(`${id}.g.pattern`, "patterns", "Pattern"),
  size: (id) => seg(`${id}.g.size`, ["XS", "S", "M", "L", "XL"], "Size"), width: (id) => step(`${id}.g.width`, 1, 8, 1, "", "Width"),
  mins: (id) => step(`${id}.g.mins`, 1, 120, 1, "min", "Minutes"), bag: (id) => step(`${id}.g.bag`, 5, 100, 5, "%", "Backpack percent"),
  ret: (id) => seg(`${id}.g.ret`, ["Walk", "Reset", "Whirligig"], "Return to hive"), start: (id) => sel(`${id}.g.start`, "starts", "Start location"), dist: (id) => step(`${id}.g.dist`, 1, 10, 1, "", "Distance"),
  turn: (id) => seg(`${id}.g.turn`, ["None", "Left", "Right"], "Camera turn"), turns: (id) => step(`${id}.g.turns`, 1, 4, 1, "", "Turns"),
};
const playBtn = (label = true) => `<button class="btn go ${S.running ? "on" : ""}" data-act="run">${ic(S.running ? "stop" : "play", 16)}${label ? `${S.running ? "Stop" : "Start"} <kbd>${S.running ? "F3" : "F1"}</kbd>` : ""}</button>`;
const now = () => on()[S.at % Math.max(1, on().length)];
const next = (n) => { const l = on(); return Array.from({ length: Math.min(n, l.length - 1) }, (_, i) => l[(S.at + 1 + i) % l.length]); };
const len = (t) => (t.g ? t.g.mins * 60 : 60);
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const doing = (t) => (t.g ? `Gathering with ${t.g.pattern}` : t.desc);
const summary = (t) => (t.g ? `${t.g.pattern}, ${t.g.mins} min` : t.every ? `Every ${t.every}` : t.cat === "quests" ? "Quest giver" : t.id === "vic" ? "At night" : "Automatic");

let view;
function draw() {
  const app = document.getElementById("app"), keep = {};
  app.querySelectorAll("[data-keep]").forEach((e) => { keep[e.dataset.keep] = e.scrollTop; });
  const a = document.activeElement, focus = a && a.dataset && ["sw", "set", "step", "sel", "num", "pick", "act", "cat", "q"].map((k) => (a.dataset[k] != null ? `[data-${k}="${a.dataset[k]}"]${a.dataset.v ? `[data-v="${a.dataset.v}"]` : ""}${a.dataset.by ? `[data-by="${a.dataset.by}"]` : ""}` : "")).filter(Boolean)[0];
  app.innerHTML = view();
  app.querySelectorAll("[data-keep]").forEach((e) => { e.scrollTop = keep[e.dataset.keep] || 0; });
  if (focus) { const f = app.querySelector(focus); if (f) { f.focus({ preventScroll: true }); if (f.dataset.q != null) f.setSelectionRange(99, 99); } }
}
function live() { // only the ticking parts change each second
  const t = now(); if (!t || !S.running) return;
  document.querySelectorAll("[data-live=time]").forEach((e) => { e.textContent = mmss(S.sec); });
  document.querySelectorAll("[data-live=left]").forEach((e) => { e.textContent = mmss(len(t) - S.sec); });
  document.querySelectorAll("[data-live=bar]").forEach((e) => { e.style.width = `${(S.sec / len(t)) * 100}%`; });
}
setInterval(() => { if (!S.running) return; S.sec += 1; if (S.sec >= len(now())) { S.at = (S.at + 1) % on().length; S.sec = 0; draw(); } live(); }, 1000);

const closeMenu = () => document.querySelectorAll(".menu").forEach((m) => m.remove());
function openMenu(btn) {
  const p = btn.dataset.sel, list = LISTS[btn.dataset.list], r = btn.getBoundingClientRect(), m = document.createElement("div");
  m.className = "menu"; m.setAttribute("role", "listbox");
  m.innerHTML = list.map((v) => `<button role="option" data-set="${p}" data-v="${v}" aria-selected="${get(p) === v}">${btn.dataset.list === "fields" ? stamp(v, 20) : ""}${v}</button>`).join("");
  document.body.append(m);
  m.style.minWidth = `${r.width}px`; m.style.left = `${Math.min(r.left, innerWidth - m.offsetWidth - 8)}px`;
  m.style.top = `${r.bottom + 4 + m.offsetHeight > innerHeight ? Math.max(8, r.top - m.offsetHeight - 4) : r.bottom + 4}px`;
  const cur = m.querySelector("[aria-selected=true]") || m.firstChild; cur.focus({ preventScroll: true }); cur.scrollIntoView({ block: "nearest" });
}
const clamp = (v, d) => Math.max(+d.min, Math.min(+d.max, v));
addEventListener("click", (e) => {
  const b = e.target.closest("[data-sw],[data-set],[data-step],[data-sel],[data-pick],[data-act],[data-cat]");
  const had = document.querySelector(".menu");
  if (!e.target.closest(".menu") || (b && b.dataset.set)) closeMenu();
  if (!b) { if (S.open && !e.target.closest("[data-pop]")) { S.open = ""; draw(); } return; }
  const d = b.dataset;
  if (d.sel) { if (!had) openMenu(b); return; }
  if (d.sw) put(d.sw, !get(d.sw));
  else if (d.set) put(d.set, d.v);
  else if (d.step) put(d.step, clamp(+get(d.step) + +d.by, d));
  else if (d.pick) { S.sel = d.pick; if (d.open != null) S.open = S.open === d.pick ? "" : d.pick; }
  else if (d.cat) { S.cat = d.cat; const f = inCat(d.cat)[0]; if (f) S.sel = (inCat(d.cat).find((t) => t.on) || f).id; }
  else if (d.act === "run") { S.running = !S.running; if (S.running) { S.sec = 0; S.at = 0; } }
  else if (d.act === "logs") S.logs = !S.logs;
  else if (d.act === "close") S.open = "";
  else if (d.act === "addfield") { const free = LISTS.fields.find((f) => !S.tasks.some((t) => t.g && t.name === f)), id = `g${Date.now()}`; if (!free) return; S.tasks.splice(on().length, 0, T(id, "gather", free, FIELDS[free][0], "", true, "", { g: field(free) })); S.sel = id; }
  draw();
});
addEventListener("change", (e) => { const d = e.target.dataset; if (d && d.num) { put(d.num, clamp(parseInt(e.target.value, 10) || +d.min, d)); draw(); } });
addEventListener("input", (e) => { if (e.target.dataset.q != null) { S.q = e.target.value; draw(); } });
addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeMenu(); if (S.open) { S.open = ""; draw(); } }
  if (e.target.closest(".menu") && /^Arrow(Up|Down)$/.test(e.key)) { e.preventDefault(); const n = e.target[e.key === "ArrowUp" ? "previousSibling" : "nextSibling"]; if (n) n.focus(); }
  else if (/^Arrow(Left|Right)$/.test(e.key) && e.target.tagName !== "INPUT" && parent !== window) parent.postMessage({ go: e.key === "ArrowLeft" ? -1 : 1 }, "*");
});
let drag;
addEventListener("dragstart", (e) => { const r = e.target.closest("[data-drag]"); if (r) { drag = r.dataset.drag; e.dataTransfer.effectAllowed = "move"; } });
addEventListener("dragover", (e) => {
  const r = drag && e.target.closest("[data-drag]"); if (!r) return; e.preventDefault(); if (r.dataset.drag === drag) return;
  const cur = now(), a = S.tasks.findIndex((t) => t.id === drag), b = S.tasks.findIndex((t) => t.id === r.dataset.drag);
  S.tasks.splice(b, 0, S.tasks.splice(a, 1)[0]); S.at = Math.max(0, on().indexOf(cur)); draw();
});
addEventListener("dragend", () => { drag = null; });
function start(v) { view = v; draw(); live(); }
