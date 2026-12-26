// PROTOTYPE, throwaway. The nine pages for drafts 7-11: same names and settings as the app, sample values.
S.cat = Q.get("cat") || "home"; S.sub = Q.get("sub") || "Bee Swarm"; S.x = {};
const NAV = [["home", "Home"], ["gather", "Gather"], ["collect", "Collect"], ["kill", "Kill"], ["boost", "Boost"], ["planters", "Planters"], ["quests", "Quests"], ["tools", "Tools"], ["config", "Config"]];
// [key, label, type, options, value, note]
const SETS = {
  planters: { "Planter Settings": [["pmode", "Planter mode", "sel", ["Off", "Manual", "Auto"], "Auto"], ["pmax", "Max Planters", "step", [1, 3, 1, ""], 3], ["pharv", "Harvest Every X Hours", "step", [1, 24, 1, "h"], 4], ["pfull", "Harvest When Full", "sw", 0, false], ["ploot", "Collect Planter Loot", "sw", 0, true], ["phold", "Hold Planter Timers", "sw", 0, false, "Keep the timers while the macro is stopped"]] },
  config: {
    "Bee Swarm": { Hive: [["slot", "Preferred Hive Slot", "sel", ["1", "2", "3", "4", "5", "6"], "3", "1 is closest to the red cannon"], ["claim", "Hive Claim Method", "sel", ["Detect", "Check"], "Detect"], ["speed", "Movespeed", "step", [10, 60, 1, ""], 29, "Your movespeed without any haste"], ["bees", "Bees", "step", [1, 50, 1, ""], 42], ["haste", "Enable Haste Compensation", "sw", 0, true], ["walk", "Walk to Fields", "sw", 0, false, "Instead of using the cannon"]], Converting: [["balloon", "Convert Balloon", "sel", ["Always", "Every", "Never"], "Every"], ["tool", "Disable Tool at Hive", "sw", 0, false]] },
    "Task Rules": { "Task Rules": [["rules", "Rules", "btn", "Add rule", 0, "Run a task only when something is true"]] },
    "Rejoin & Recovery": { Joining: [["always", "Always Rejoin", "sw", 0, true], ["sched", "Scheduled Rejoin Mode", "sel", ["Every X Hours", "Daily Time"], "Every X Hours"]], Failsafes: [["cannon", "Max Cannon Attempts Before Rejoin", "step", [1, 20, 1, ""], 5], ["resync", "Cannon Misses Before Hive Slot Recheck", "step", [1, 20, 1, ""], 3]] },
    "App Settings": { Appearance: [["font", "Font", "sel", ["Default (Poppins)"], "Default (Poppins)"], ["tsize", "Text Size", "sel", ["80%", "90%", "100%", "110%", "125%", "150%"], "100%"]], "Mini Window": [["mini", "Mini Window", "btn", "Open"], ["ontop", "Always on Top", "sw", 0, true]], Keybinds: [["k1", "Start Macro Keybind", "btn", "F1"], ["k2", "Pause/Resume Macro Keybind", "btn", "F2"], ["k3", "Stop Macro Keybind", "btn", "F3"]], Updates: [["upd", "Update Fuzzy Macro", "btn", "Check for updates"]] },
    Discord: { Discord: [["deliv", "Delivery Mode", "sel", ["Use Both", "Use Webhook", "Use Discord Bot"], "Use Webhook"], ["hook", "Webhook URL", "btn", "Set"], ["time", "Webhook Time Format", "sel", ["12", "24"], "24"]] },
    "User Profiles": { Profiles: [["prof", "Main", "btn", "In use"], ["prof2", "Blue hive", "btn", "Switch"], ["prof3", "New profile", "btn", "Create"]] },
  },
};
const TOOLS = [["Auto Clicker", "Clicks for you at a set speed"], ["Hotbar Buff", "Uses hotbar items on a timer"], ["Alarms", "Reminds you at a set time"], ["Bond Calculator", "Treats needed for a bee level"], ["Ticket Price Calculator", "What an item costs in tickets"], ["Auto Gifted Basic Bee", "Rolls until you get one"], ["Server Hop", "Finds an emptier or fuller server"], ["SSA Roller (BETA)", "Rolls Star Sign Amulets"]];
const eachRow = (o) => Object.values(o).forEach((v) => (Array.isArray(v) ? v.forEach((r) => { S.x[r[0]] = r[4]; if (r[2] === "sel") LISTS[r[0]] = r[3]; }) : eachRow(v)));
eachRow(SETS);
const ctl = ([k, label, type, o]) => (type === "sw" ? sw(`S.x.${k}`, label) : type === "sel" ? sel(`S.x.${k}`, k, label) : type === "step" ? step(`S.x.${k}`, ...o, label) : `<button class="btn">${o}</button>`);
const srow = (r) => `<div class="srow"><div class="grow"><b>${r[1]}</b>${r[5] ? `<small>${r[5]}</small>` : ""}</div><div class="c">${ctl(r)}</div></div>`;
const groups = (o, cls = "card") => Object.entries(o).map(([h, rows]) => `<section class="${cls} grp"><h2>${h}</h2>${rows.map(srow).join("")}</section>`).join("");
const subtabs = () => `<div class="subs">${Object.keys(SETS.config).map((k) => `<button data-set="S.sub" data-v="${esc(k)}" aria-pressed="${S.sub === k}">${esc(k)}</button>`).join("")}</div>`;
const config = (cls) => groups(SETS.config[S.sub] || SETS.config["Bee Swarm"], cls);
const nav = (n = 20) => NAV.map(([k, v]) => `<button data-cat="${k}" aria-current="${S.cat === k}" title="${v}">${side(k, n)}<span>${v}</span></button>`).join("");
const logs = (n = 9) => S.log.slice(-n).map(([a, b]) => `<div><span class="num dim">${a}</span><span>${b}</span></div>`).join("");
const planterRows = () => S.planters.map(([p, f, t, v]) => `<div class="pl row">${planterImg(p, 38)}<div class="grow"><div class="row"><b class="grow">${f}</b><span class="dim num">${t}</span></div><div class="bar"><i style="width:${v}%"></i></div></div></div>`).join("");
const order = (s = 24) => on().map((t) => `<div class="o ${S.running && t === now() ? "cur" : ""}" data-drag="${t.id}" draggable="true">${art(t, s)}<span class="grow cut">${t.name}</span><span class="dim">${CATS[t.cat][0]}</span></div>`).join("");
const modeSel = () => sel("S.mode", "modes", "Macro mode");
const status = () => { const n = now(); return S.running ? `${n.name}` : "Stopped"; };
const pause = (label = true) => `<button class="btn" ${S.running ? "" : 'disabled style="opacity:.45;cursor:default"'}>${ic("pause", 16)}${label ? "Pause <kbd>F2</kbd>" : ""}</button>`;
const gtogs = (i) => swr(`${i}.g.shift`, "Shift lock") + swr(`${i}.g.drift`, "Drift compensation") + swr(`${i}.g.goo`, "Use goo") + swr(`${i}.g.lr`, "Invert left/right") + swr(`${i}.g.fb`, "Invert forward/back");
const gform = (i) => `${fld("Field", C.field(i))}${fld("Pattern", C.pattern(i))}${fld("Size", C.size(i))}${fld("Width", C.width(i))}${fld("Gather for", C.mins(i))}${fld("Stop when backpack is", C.bag(i))}${fld("Return to hive", C.ret(i))}${fld("Start location", C.start(i))}${fld("Distance from center", C.dist(i))}${fld("Camera turn", C.turn(i))}${fld("Number of turns", C.turns(i))}`;
const short = (t) => t.name.replace(" Dispenser", "");
