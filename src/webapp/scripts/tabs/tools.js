async function runToolCall(methodName, messageId, refreshFn, errorLabel, args = []) {
  try {
    const result = await eel[methodName](...args)();
    const message = document.getElementById(messageId);
    if (message && result && result.message) {
      message.textContent = result.message;
    }
    await refreshFn();
  } catch (error) {
    console.error(errorLabel, error);
  }
}

// Start and Stop take the same place in a tool's bar, and only one of them applies at a time.
function showToolRunning(prefix, running) {
  const start = document.getElementById(`${prefix}start`);
  const stop = document.getElementById(`${prefix}stop`);
  if (start) start.style.display = running ? "none" : "";
  if (stop) stop.style.display = running ? "" : "none";
}

// The newest status of each tool, for the cards.
const toolStates = {};

function describeToolCard(id, text, live) {
  describeCard(id, text);
  document.getElementById(id)?.classList.toggle("live", !!live);
}

// Say on each card what its tool is doing, or what it is set to do.
function updateToolCards() {
  if (!document.getElementById("tools-autoclicker")) return;
  const value = (id) => document.getElementById(id).value;
  const checked = (id) => document.getElementById(id).checked;
  const running = (status) => !!status?.running;

  describeToolCard("tools-autoclicker", running(toolStates.autoClicker) ? "Running" : `Every ${value("autoclicker-interval-ms")} ms`, running(toolStates.autoClicker));

  const hotbar = toolStates.hotbarBuff;
  const paused = hotbar?.state === "paused";
  const slots = slotArray.filter((slot) => !timersSkipSlot(slot) && checked(`hotbar_buff_tool_slot${slot}_enabled`)).length;
  describeToolCard("tools-hotbar-buff", paused ? "Paused" : running(hotbar) ? "Running" : `${slots} of 7 slots on`, paused || running(hotbar));

  const boost = toolStates.boostTracker;
  describeToolCard("tools-boost-tracker", !running(boost) ? "Shows your boosts" : boost.state === "unreadable" ? "Can't read buffs" : "Running", running(boost));

  const alarms = toolStates.alarms || [];
  const ringing = alarms.some((alarm) => alarm.alerting);
  const counting = alarms.filter((alarm) => alarm.running).length;
  const total = `${alarmList.length || "No"} alarm${alarmList.length === 1 ? "" : "s"}`;
  describeToolCard("tools-alarms", ringing ? "Ringing" : counting ? `${counting} running` : total, ringing || counting);

  const comparing = checked("compare_patterns");
  describeToolCard("tools-compare-patterns", !comparing ? "Off" : getInputValue("compare_patterns_mode") === "auto" ? "Picks the best" : "Records trips", comparing);

  const pauses = [["gifted-other", "Gifted"], ["legendary", "Legendary"], ["mythic", "Mythic"]].filter(([id]) => checked(`auto-gifted-basic-bee-pause-${id}`));
  describeToolCard("tools-auto-gifted-basic-bee", running(toolStates.giftedBee) ? "Running" : pauses.length ? `Pauses on ${pauses.map(([, name]) => name).join(", ")}` : "Gifted Basic only", running(toolStates.giftedBee));

  const passive = SSA_PASSIVES[value("ssa-main-passive")];
  const stats = Array.from(document.querySelectorAll("#ssa-stat-rows select")).filter((select) => select.value).length;
  describeToolCard("tools-ssa-roller", running(toolStates.ssaRoller) ? "Running" : `${passive}, ${stats} stat${stats === 1 ? "" : "s"}`, running(toolStates.ssaRoller));

  const hop = toolStates.serverHop;
  describeToolCard("tools-server-hop", hop?.paused ? "Paused" : hop?.hopping ? "Hopping" : checked("server_hop_keep_hopping") ? "Keeps hopping" : "One server", hop?.hopping);

  describeToolCard("tools-server-finder", serverFinder.servers.length ? `${serverFinder.servers.length} listed` : "Shared private servers");

  describeToolCard("tools-bond-calculator", `Level ${value("bond-calc-start-level")} to ${value("bond-calc-end-level")}`);
  describeToolCard("tools-ticket-calculator", `Next costs ${formatCompactHoney(normalizeTicketPrice(value("ticket-calc-next-price"), value("ticket-calc-next-price-unit")))}`);
}

let autoClickerTimer = null;
const TOOL_SESSION_ID = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
const AUTOCLICKER_MIN_INTERVAL = 10;
const AUTOCLICKER_DEFAULT_INTERVAL = 100;
const AUTOCLICKER_DEFAULT_START_DELAY = 3;
const AUTO_GIFTED_BASIC_BEE_DEFAULT_DELAY = 3;
const TICKET_CALC_DEFAULT_NEXT_PRICE = 100000;
const TICKET_CALC_MAX_TICKETS = 100000;
const TICKET_CALC_PRESETS = [10, 100, 500];
const TICKET_CALC_MID_BRANCH_START = 499;
const TICKET_CALC_LATE_BRANCH_START = 50000;
const TICKET_CALC_LATE_BRANCH_BASE = 1e11;
const TICKET_CALC_LATE_BRANCH_SCALE = 1e7;
const TICKET_CALC_LATE_BRANCH_EXPONENT = 37 / 20;

const TREAT_COST_HONEY = 10000;
const BOND_REQUIREMENTS = [
  0,
  10,
  40,
  200,
  750,
  4000,
  15000,
  60000,
  270000,
  450000,
  1200000,
  2000000,
  4000000,
  7000000,
  15000000,
  120000000,
  450000000,
  1900000000,
  7500000000,
  15000000000,
  475000000000,
  4500000000000,
  95000000000000,
  900000000000000,
  9000000000000000,
];

function formatCompactHoney(value) {
  const units = [
    { threshold: 1e18, suffix: "Qn" },
    { threshold: 1e15, suffix: "Qd" },
    { threshold: 1e12, suffix: "T" },
    { threshold: 1e9, suffix: "B" },
    { threshold: 1e6, suffix: "M" },
    { threshold: 1e3, suffix: "K" },
  ];
  const compactFormatter = new Intl.NumberFormat(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });

  const absValue = Math.abs(value);
  for (const unit of units) {
    if (absValue >= unit.threshold) {
      const scaled = value / unit.threshold;
      return `${compactFormatter.format(scaled)} ${unit.suffix}`;
    }
  }

  return compactFormatter.format(value);
}

function formatWholeNumber(value) {
  return Math.round(value).toLocaleString();
}

function getBondCalcElements() {
  return {
    start: document.getElementById("bond-calc-start-level"),
    end: document.getElementById("bond-calc-end-level"),
    bonus: document.getElementById("bond-calc-bonus"),
    beeCount: document.getElementById("bond-calc-bee-count"),
    warning: document.getElementById("bond-calc-warning"),
    totalBond: document.getElementById("bond-calc-total-bond"),
    totalTreatsLabel: document.getElementById("bond-calc-total-treats-label"),
    totalTreats: document.getElementById("bond-calc-total-treats"),
    totalCostOne: document.getElementById("bond-calc-total-cost-one"),
    totalCostBeesLabel: document.getElementById("bond-calc-total-cost-bees-label"),
    totalCostBees: document.getElementById("bond-calc-total-cost-bees"),
    breakdownCostBeesLabel: document.getElementById("bond-calc-breakdown-cost-bees-label"),
    breakdown: document.getElementById("bond-calc-breakdown"),
  };
}

function calculateTreatsForBond(bond, bonusPercent) {
  // Treat 100% as the base (no bonus). Any input is interpreted as total
  // Bond from Treats %. We compute the effective bonus relative to 100%
  // (e.g., input 120 -> effective 20). Ensure the effective bonus
  // never goes below 0.
  const effectiveBonus = Math.max(0, (Number(bonusPercent) || 0) - 100);
  const bondPerTreat = 10 * (1 + effectiveBonus / 100);
  return Math.ceil(bond / bondPerTreat);
}

function buildBondBreakdownRows(startLevel, endLevel, bonusPercent, beeCount) {
  const rows = [];

  for (let level = startLevel; level < endLevel; level++) {
    const bond = BOND_REQUIREMENTS[level] || 0;
    const treats = calculateTreatsForBond(bond, bonusPercent);
    const costPerBee = treats * TREAT_COST_HONEY;
    const costForBees = costPerBee * beeCount;

    rows.push({
      label: `${level} -> ${level + 1}`,
      bond,
      treats,
      costPerBee,
      costForBees,
    });
  }

  return rows;
}

function updateBondTreatCalculator(event) {
  const el = getBondCalcElements();
  if (!el.start || !el.end || !el.bonus || !el.beeCount || !el.breakdown) return;

  const startLevel = parseInt(el.start.value, 10);
  const endLevel = parseInt(el.end.value, 10);
  let bonusPercent = parseFloat(el.bonus.value);
  let beeCount = parseInt(el.beeCount.value, 10);

  if (Number.isNaN(bonusPercent) || bonusPercent < 0) bonusPercent = 0;
  if (bonusPercent > 300) bonusPercent = 300;

  if (Number.isNaN(beeCount) || beeCount < 1) beeCount = 1;
  if (beeCount > 50) beeCount = 50;
  // Not while typing: an empty box would get its minimum back before the first digit.
  if (event?.type !== "input") {
    el.bonus.value = bonusPercent;
    el.beeCount.value = beeCount;
  }

  if (el.totalTreatsLabel) {
    el.totalTreatsLabel.textContent = `Treats Needed (${beeCount} Bee${beeCount === 1 ? "" : "s"})`;
  }
  if (el.totalCostBeesLabel) {
    el.totalCostBeesLabel.textContent = `Cost (${beeCount} Bee${beeCount === 1 ? "" : "s"})`;
  }
  if (el.breakdownCostBeesLabel) {
    el.breakdownCostBeesLabel.textContent = `Cost for ${beeCount} Bee${beeCount === 1 ? "" : "s"}`;
  }

  if (startLevel >= endLevel) {
    el.warning.style.display = "block";
    el.warning.textContent = "Final level must be higher than initial level.";

    el.totalBond.textContent = "0";
    el.totalTreats.textContent = "0";
    el.totalCostOne.textContent = "0";
    el.totalCostBees.textContent = "0";
    el.breakdown.innerHTML = "";
    return;
  }

  el.warning.style.display = "none";

  const rows = buildBondBreakdownRows(startLevel, endLevel, bonusPercent, beeCount);
  const totals = rows.reduce(
    (acc, row) => {
      acc.bond += row.bond;
      acc.treats += row.treats;
      acc.costOne += row.costPerBee;
      return acc;
    },
    { bond: 0, treats: 0, costOne: 0 }
  );
  const totalTreatsForBees = totals.treats * beeCount;
  const totalCostForBees = totals.costOne * beeCount;

  el.totalBond.textContent = formatCompactHoney(totals.bond);
  el.totalTreats.textContent = formatCompactHoney(totalTreatsForBees);
  el.totalCostOne.textContent = formatCompactHoney(totals.costOne);
  el.totalCostBees.textContent = formatCompactHoney(totalCostForBees);

  el.breakdown.innerHTML = rows
    .map(
      (row) => `
      <tr>
        <td>${row.label}</td>
        <td>${formatWholeNumber(row.bond)}</td>
        <td>${formatWholeNumber(row.treats)}</td>
        <td>${formatCompactHoney(row.costPerBee)}</td>
        <td>${formatCompactHoney(row.costForBees)}</td>
      </tr>
    `
    )
    .join("");
}

function initializeBondTreatCalculator() {
  const el = getBondCalcElements();
  if (!el.start || !el.end || !el.bonus || !el.beeCount) return;

  [el.start, el.end, el.bonus, el.beeCount].forEach((input) => {
    input.addEventListener("change", updateBondTreatCalculator);
    input.addEventListener("input", updateBondTreatCalculator);
  });

  updateBondTreatCalculator();
}

function getTicketCalcElements() {
  return {
    nextPrice: document.getElementById("ticket-calc-next-price"),
    nextPriceUnit: document.getElementById("ticket-calc-next-price-unit"),
    customAmount: document.getElementById("ticket-calc-custom-amount"),
    budget: document.getElementById("ticket-calc-budget"),
    budgetUnit: document.getElementById("ticket-calc-budget-unit"),
    warning: document.getElementById("ticket-calc-warning"),
    max: document.getElementById("ticket-calc-max"),
    maxCost: document.getElementById("ticket-calc-max-cost"),
    presetBreakdown: document.getElementById("ticket-calc-presets-breakdown"),
  };
}

function normalizeTicketPrice(value, unit) {
  const multiplier = Number(unit) || 1;
  let price = Math.round(((Number(value) || 0) * multiplier) / 1000) * 1000;
  if (price < TICKET_CALC_DEFAULT_NEXT_PRICE) price = TICKET_CALC_DEFAULT_NEXT_PRICE;
  return price;
}

function getTicketsBoughtFromNextPrice(nextPrice) {
  if (nextPrice === TICKET_CALC_DEFAULT_NEXT_PRICE) return 0;
  if (nextPrice < 102000) return 1;

  // Branch boundaries come from the forward function so the two directions cannot drift apart.
  const midBranchMinPrice = getTicketPriceAfterBought(TICKET_CALC_MID_BRANCH_START);
  const lateBranchMinPrice = getTicketPriceAfterBought(TICKET_CALC_LATE_BRANCH_START + 1);

  if (nextPrice >= lateBranchMinPrice) {
    const pastLateBranchStart =
      (nextPrice / 1000 - 1 - TICKET_CALC_LATE_BRANCH_BASE / 1000) / (TICKET_CALC_LATE_BRANCH_SCALE / 1000);
    const lateBranchOffset = Math.floor(Math.pow(pastLateBranchStart, 1 / TICKET_CALC_LATE_BRANCH_EXPONENT)) + 1;
    return TICKET_CALC_LATE_BRANCH_START + lateBranchOffset;
  }

  const scaledPrice = nextPrice / 1000 - 100;
  const inverseExponent = nextPrice < midBranchMinPrice ? 5 / 6 : 10 / 17;
  return Math.floor(Math.pow(scaledPrice, inverseExponent)) + 1;
}

function getTicketPriceAfterBought(ticketsBought) {
  if (ticketsBought <= 0) return TICKET_CALC_DEFAULT_NEXT_PRICE;
  if (ticketsBought === 1) return 101000;

  if (ticketsBought > TICKET_CALC_LATE_BRANCH_START) {
    const pastLateBranchStart = ticketsBought - TICKET_CALC_LATE_BRANCH_START;
    const lateBranchPrice =
      TICKET_CALC_LATE_BRANCH_BASE / 1000 +
      (TICKET_CALC_LATE_BRANCH_SCALE / 1000) * Math.pow(pastLateBranchStart, TICKET_CALC_LATE_BRANCH_EXPONENT);
    // This branch has no 100,000 term, so the ceiling applies to the price itself.
    return Math.ceil(lateBranchPrice) * 1000;
  }

  const exponent = ticketsBought < TICKET_CALC_MID_BRANCH_START ? 6 / 5 : 17 / 10;
  return Math.ceil(Math.pow(ticketsBought, exponent) + 99) * 1000;
}

// buys up to maxTickets, stopping before the total would pass the budget
function calculateTicketPurchase(nextPrice, maxTickets, budget = Infinity) {
  const ticketsAlreadyBought = getTicketsBoughtFromNextPrice(nextPrice);
  let totalCost = 0;
  let tickets = 0;

  while (tickets < maxTickets) {
    const ticketPrice = tickets === 0 ? nextPrice : getTicketPriceAfterBought(ticketsAlreadyBought + tickets);
    if (totalCost + ticketPrice > budget) break;
    totalCost += ticketPrice;
    tickets += 1;
  }

  return { tickets, totalCost };
}

function updateTicketPriceCalculator(event) {
  const el = getTicketCalcElements();
  if (!el.nextPrice || !el.nextPriceUnit || !el.customAmount || !el.budget || !el.budgetUnit || !el.presetBreakdown) return;

  const rawNextPrice = Number(el.nextPrice.value);
  const nextPrice = normalizeTicketPrice(el.nextPrice.value, el.nextPriceUnit.value);
  const budget = Math.max(0, (Number(el.budget.value) || 0) * (Number(el.budgetUnit.value) || 1));
  let customAmount = Math.floor(Number(el.customAmount.value) || 1);

  if (customAmount < 1) customAmount = 1;
  if (customAmount > TICKET_CALC_MAX_TICKETS) customAmount = TICKET_CALC_MAX_TICKETS;
  if (event?.type !== "input") el.customAmount.value = customAmount;

  if (el.warning) {
    const rawWholePrice = rawNextPrice * (Number(el.nextPriceUnit.value) || 1);
    const isRounded = Number.isFinite(rawWholePrice) && rawWholePrice > 0 && rawWholePrice !== nextPrice;
    el.warning.style.display = isRounded ? "block" : "none";
    el.warning.textContent = "Ticket prices below 100K are raised to 100K, and prices are rounded to the nearest 1,000 honey.";
  }

  const budgetPurchase = calculateTicketPurchase(nextPrice, TICKET_CALC_MAX_TICKETS, budget);

  el.max.textContent = formatWholeNumber(budgetPurchase.tickets);
  el.maxCost.textContent = formatCompactHoney(budgetPurchase.totalCost);

  const rows = [...TICKET_CALC_PRESETS, customAmount].filter(
    (amount, index, amounts) => amounts.indexOf(amount) === index
  );

  const presetRows = rows.map((amount) => {
    const preset = calculateTicketPurchase(nextPrice, amount);
    const label = amount === customAmount && !TICKET_CALC_PRESETS.includes(amount) ? `${formatWholeNumber(amount)} Tickets (Custom)` : `${formatWholeNumber(amount)} Tickets`;
    return `
      <tr>
        <td>${label}</td>
        <td>${formatCompactHoney(preset.totalCost)}</td>
      </tr>
    `;
  });

  presetRows.push(`
    <tr>
      <td>Max (${formatWholeNumber(budgetPurchase.tickets)} Tickets)</td>
      <td>${formatCompactHoney(budgetPurchase.totalCost)}</td>
    </tr>
  `);

  el.presetBreakdown.innerHTML = presetRows.join("");
}

function initializeTicketPriceCalculator() {
  const el = getTicketCalcElements();
  if (!el.nextPrice || !el.nextPriceUnit || !el.customAmount || !el.budget || !el.budgetUnit) return;

  [el.nextPrice, el.nextPriceUnit, el.customAmount, el.budget, el.budgetUnit].forEach((input) => {
    input.addEventListener("change", updateTicketPriceCalculator);
    input.addEventListener("input", updateTicketPriceCalculator);
  });

  updateTicketPriceCalculator();
}

function getAutoClickerInterval() {
  const input = document.getElementById("autoclicker-interval-ms");
  if (!input) return AUTOCLICKER_DEFAULT_INTERVAL;

  let interval = parseInt(input.value, 10);
  if (Number.isNaN(interval)) interval = AUTOCLICKER_DEFAULT_INTERVAL;
  if (interval < AUTOCLICKER_MIN_INTERVAL) interval = AUTOCLICKER_MIN_INTERVAL;

  input.value = interval;
  return interval;
}

function getAutoClickerStartDelay() {
  const input = document.getElementById("autoclicker-start-delay-seconds");
  if (!input) return AUTOCLICKER_DEFAULT_START_DELAY;

  let delay = parseInt(input.value, 10);
  if (Number.isNaN(delay)) delay = AUTOCLICKER_DEFAULT_START_DELAY;
  delay = Math.min(10, Math.max(0, delay));

  input.value = delay;
  return delay;
}

async function refreshToolStopHotkey() {
  try {
    const settings = await loadAllSettings();
    const stopKey = settings.stop_keybind ?? "F3";
    const autoClickerStartKey = settings.autoclicker_keybind || "";
    const autoGiftedBasicBeeStartKey = settings.auto_gifted_basic_bee_start_keybind || "";

    const setText = (id, text) => {
      const element = document.getElementById(id);
      if (element) element.textContent = text;
    };
    setText("autoclicker_start_hotkey", autoClickerStartKey);
    setText("autoclicker_stop_hotkey", stopKey);
    setText("auto-gifted-basic-bee-stop-hotkey", stopKey);
    setText("ssa-roller-stop-hotkey", stopKey);
    setText("auto-gifted-basic-bee-start-hotkey", autoGiftedBasicBeeStartKey);
    setText("hotbar-buff-start-hotkey", settings.hotbar_buff_start_keybind ?? "F4");
    setText("hotbar-buff-pause-hotkey", settings.pause_keybind ?? "F2");
    setText("hotbar-buff-stop-hotkey", stopKey);
  } catch (error) {
    console.error("Failed to load tool stop hotkey:", error);
  }
}

function onAutoClickerIntervalChange() {
  saveToolInput("autoclicker-interval-ms", getAutoClickerInterval());
}

function onAutoClickerStartDelayChange() {
  saveToolInput("autoclicker-start-delay-seconds", getAutoClickerStartDelay());
}

// The Auto Clicker and Auto Gifted Basic Bee inputs saved with the profile. An id with _ for - is the setting's name.
// The ids differ from the names so loadInputs, which also runs on late replies, leaves these to fillToolInputs.
const TOOL_INPUTS = "#autoclicker-interval-ms, #autoclicker-start-delay-seconds, #auto-gifted-basic-bee-delay, [id^='auto-gifted-basic-bee-pause-']";
const toolInputSetting = (id) => id.replace(/-/g, "_");
const editedToolInputs = new Set(); // changed since the last settings read began, so its reply is out of date for them
let toolSettingsRead = 0;

document.addEventListener("input", (event) => {
  if (event.target.matches(TOOL_INPUTS)) editedToolInputs.add(event.target.id);
});

function saveToolInput(id, value) {
  editedToolInputs.add(id);
  eel.saveProfileSetting(toolInputSetting(id), value)().catch((error) => console.error(`Failed to save ${id}:`, error));
}

function fillToolInputs(settings) {
  document.querySelectorAll(TOOL_INPUTS).forEach((input) => {
    if (editedToolInputs.has(input.id)) return;
    const value = settings[toolInputSetting(input.id)];
    if (value !== undefined) input[input.type === "checkbox" ? "checked" : "value"] = value;
  });
}

function renderAutoClickerStatus(status) {
  if (!status) return;

  autoClickerTimer = status.running ? true : null;

  toolStates.autoClicker = status;
  showToolRunning("autoclicker_", status.running);

  const statusElement = document.getElementById("autoclicker_status");
  if (statusElement) {
    statusElement.textContent = status.message || "Ready";
  }
}

// "Ready" already says that a tool is idle
function toolStateText(state) {
  return !state || state === "idle" ? "" : state[0].toUpperCase() + state.slice(1).replace(/_/g, " ");
}

async function refreshAutoClickerStatus() {
  try {
    const status = await eel.getAutoClickerStatus()();
    renderAutoClickerStatus(status);
  } catch (error) {
    console.error("Failed to refresh auto clicker status:", error);
  }
}

async function syncToolSessionState() {
  try {
    const result = await eel.syncToolSession(TOOL_SESSION_ID)();

    if (result?.status?.auto_clicker) {
      renderAutoClickerStatus(result.status.auto_clicker);
    }

    if (result?.status?.auto_gifted_basic_bee) {
      renderAutoGiftedBasicBeeStatus(result.status.auto_gifted_basic_bee);
    }

    if (result?.status?.ssa_roller) {
      renderSsaRollerStatus(result.status.ssa_roller);
    }

    if (result?.status?.hotbar_buff) {
      renderHotbarBuffStatus(result.status.hotbar_buff);
    }
  } catch (error) {
    console.error("Failed to sync tool session:", error);
  }
}

async function startAutoClicker() {
  if (autoClickerTimer) return;

  try {
    const result = await eel.startAutoClickerTool(
      getAutoClickerInterval(),
      getAutoClickerStartDelay()
    )();
    const statusElement = document.getElementById("autoclicker_status");
    if (statusElement && result && result.message) {
      statusElement.textContent = result.message;
    }
  } catch (error) {
    console.error("Failed to start auto clicker:", error);
  }

  await refreshAutoClickerStatus();
}

async function stopAutoClicker() {
  try {
    const result = await eel.stopAutoClickerTool()();
    const statusElement = document.getElementById("autoclicker_status");
    if (statusElement && result && result.message) {
      statusElement.textContent = result.message;
    }
  } catch (error) {
    console.error("Failed to stop auto clicker:", error);
  }

  await refreshAutoClickerStatus();
}

function initializeAutoClickerTool() {
  const intervalInput = document.getElementById("autoclicker-interval-ms");
  if (intervalInput && !intervalInput.value) {
    intervalInput.value = AUTOCLICKER_DEFAULT_INTERVAL;
  }
  const startDelayInput = document.getElementById("autoclicker-start-delay-seconds");
  if (startDelayInput && !startDelayInput.value) {
    startDelayInput.value = AUTOCLICKER_DEFAULT_START_DELAY;
  }

  refreshAutoClickerStatus();
}

function getAutoGiftedBasicBeeDelay() {
  const input = document.getElementById("auto-gifted-basic-bee-delay");
  if (!input) return AUTO_GIFTED_BASIC_BEE_DEFAULT_DELAY;

  let delay = parseInt(input.value, 10);
  if (Number.isNaN(delay)) delay = AUTO_GIFTED_BASIC_BEE_DEFAULT_DELAY;
  delay = Math.min(10, Math.max(1, delay));
  input.value = delay;
  return delay;
}

function getAutoGiftedBasicBeePauseSettings() {
  return {
    pause_on_gifted_basic: true,
    pause_on_gifted_other: !!document.getElementById("auto-gifted-basic-bee-pause-gifted-other")?.checked,
    pause_on_legendary: !!document.getElementById("auto-gifted-basic-bee-pause-legendary")?.checked,
    pause_on_mythic: !!document.getElementById("auto-gifted-basic-bee-pause-mythic")?.checked,
    pause_on_basic: false,
    pause_on_other: false,
  };
}

function renderAutoGiftedBasicBeeStatus(status) {
  if (!status) return;

  const state = document.getElementById("auto-gifted-basic-bee-state");
  const slot = document.getElementById("auto-gifted-basic-bee-slot");
  const eggs = document.getElementById("auto-gifted-basic-bee-eggs");
  const rj = document.getElementById("auto-gifted-basic-bee-rj");
  const rolls = document.getElementById("auto-gifted-basic-bee-rolls");
  const message = document.getElementById("auto-gifted-basic-bee-message");
  const lastText = document.getElementById("auto-gifted-basic-bee-last-text");

  toolStates.giftedBee = status;
  showToolRunning("auto-gifted-basic-bee-", status.running);
  if (state) state.textContent = toolStateText(status.state);
  if (slot) {
    slot.textContent =
      status.bee_slot_x != null && status.bee_slot_y != null
        ? `${status.bee_slot_x}, ${status.bee_slot_y}`
        : "Not captured";
  }
  if (eggs) eggs.textContent = status.basic_eggs_used ?? 0;
  if (rj) rj.textContent = status.royal_jellies_used ?? 0;
  if (rolls) rolls.textContent = status.rolls ?? 0;
  if (message) message.textContent = status.message || "Ready";
  if (lastText) lastText.textContent = lastText.parentElement.title = status.last_detected_text || "None";
}

async function refreshAutoGiftedBasicBeeStatus() {
  try {
    const status = await eel.getAutoGiftedBasicBeeStatus()();
    renderAutoGiftedBasicBeeStatus(status);
  } catch (error) {
    console.error("Failed to refresh Auto Gifted Basic Bee status:", error);
  }
}

async function startAutoGiftedBasicBeeTool() {
  await runToolCall(
    "startAutoGiftedBasicBeeTool",
    "auto-gifted-basic-bee-message",
    refreshAutoGiftedBasicBeeStatus,
    "Failed to start Auto Gifted Basic Bee tool:",
    [getAutoGiftedBasicBeeDelay(), getAutoGiftedBasicBeePauseSettings()],
  );
}

async function stopAutoGiftedBasicBeeTool() {
  await runToolCall("stopAutoGiftedBasicBeeTool", "auto-gifted-basic-bee-message", refreshAutoGiftedBasicBeeStatus, "Failed to stop Auto Gifted Basic Bee tool:");
}

function initializeAutoGiftedBasicBeeTool() {
  const delayInput = document.getElementById("auto-gifted-basic-bee-delay");
  if (delayInput) {
    delayInput.addEventListener("change", () => saveToolInput(delayInput.id, getAutoGiftedBasicBeeDelay()));
  }
  document.querySelectorAll("[id^='auto-gifted-basic-bee-pause-']").forEach((box) => {
    box.addEventListener("change", () => saveToolInput(box.id, box.checked));
  });

  refreshAutoGiftedBasicBeeStatus();
}

const SSA_PASSIVES = {
  pop: "Pop Star",
  scorch: "Scorch Star",
  gummy: "Gummy Star",
  guiding: "Guiding Star",
  saw: "Star Saw",
  shower: "Star Shower",
};
// [label, min % range]; the roller clamps Min % to the range
const SSA_STATS = {
  white: ["White Pollen", "15-70"],
  red: ["Red Pollen", "15-70"],
  blue: ["Blue Pollen", "15-70"],
  pollen: ["Pollen", "5-20"],
  gather: ["Bee Gather Pollen", "15-70"],
  convert: ["Convert Rate (105 = x1.05)", "105-125"],
  critical: ["Critical Chance", "1-7"],
  instant: ["Instant Conversion", "3-12"],
  ability: ["Bee Ability Rate", "1-7"],
};
const SSA_STAT_ROWS = 5;

function updateSsaSidePassives() {
  const main = document.getElementById("ssa-main-passive").value;
  const double = document.getElementById("ssa-double-passive").checked;
  document.querySelectorAll("#ssa-side-passives input").forEach((box) => {
    const isMain = box.value === main;
    if (isMain) box.checked = false;
    box.disabled = !double || isMain;
  });
}

function updateSsaMinPlaceholder(row) {
  const range = SSA_STATS[row.querySelector("select").value]?.[1];
  row.querySelector("input").placeholder = range ? `Min % (${range})` : "Min %";
}

// The tool page runs in an incognito browser, so the form is saved in the profile settings.
function saveSsaRollerSettings() {
  eel.saveProfileSetting("ssa_roller_settings", getSsaRollerConfig())().catch((error) => {
    console.error("Failed to save SSA Roller settings:", error);
  });
}

async function restoreSsaRollerSettings() {
  const mainSelect = document.getElementById("ssa-main-passive");
  if (!mainSelect || !mainSelect.options.length) return;

  const read = ++toolSettingsRead;
  editedToolInputs.clear();
  let saved = {};
  try {
    const settings = await loadAllSettings();
    if (read !== toolSettingsRead) return; // a newer read has begun, maybe for another profile
    fillToolInputs(settings);
    saved = settings.ssa_roller_settings || {};
  } catch (error) {
    // Keep the current form when settings cannot be read; clearing it would turn
    // a temporary RPC failure into data loss on the next edit.
    console.error("Failed to load SSA Roller settings:", error);
    return;
  }

  // Reset the whole form first: the next profile may have no saved roller config,
  // or fewer stat rows, and stale values would be saved into that profile.
  mainSelect.value = mainSelect.options[0].value;
  document.getElementById("ssa-double-passive").checked = false;
  document.querySelectorAll("#ssa-side-passives input").forEach((box) => {
    box.checked = false;
  });
  updateSsaSidePassives();
  document.querySelectorAll("#ssa-stat-rows > div").forEach((row) => {
    row.querySelector("select").value = "";
    row.querySelector("input").value = "";
    updateSsaMinPlaceholder(row);
  });
  document.getElementById("ssa-honey-limit").value = 5;
  document.getElementById("ssa-safety").checked = false;
  document.getElementById("ssa-wait-for-command").checked = true;
  document.getElementById("ssa-manual-review").checked = false;

  if (!saved.main_passive) return;
  if (SSA_PASSIVES[saved.main_passive]) mainSelect.value = saved.main_passive;
  document.getElementById("ssa-double-passive").checked = !!saved.double_passive;
  document.querySelectorAll("#ssa-side-passives input").forEach((box) => {
    box.checked = (saved.side_passives || []).includes(box.value);
  });
  updateSsaSidePassives();
  updateSubSettings();
  document.querySelectorAll("#ssa-stat-rows > div").forEach((row, index) => {
    const stat = (saved.stats || [])[index];
    if (!stat || !SSA_STATS[stat.key]) return;
    row.querySelector("select").value = stat.key;
    row.querySelector("input").value = stat.min > 0 ? stat.min : "";
    updateSsaMinPlaceholder(row);
  });
  document.getElementById("ssa-honey-limit").value = saved.honey_limit ?? 5;
  document.getElementById("ssa-safety").checked = !!saved.safety;
  document.getElementById("ssa-wait-for-command").checked = saved.wait_for_command !== false;
  document.getElementById("ssa-manual-review").checked = !!saved.manual_review;
}

function getSsaRollerConfig() {
  return {
    main_passive: document.getElementById("ssa-main-passive").value,
    double_passive: document.getElementById("ssa-double-passive").checked,
    side_passives: Array.from(document.querySelectorAll("#ssa-side-passives input:checked")).map((box) => box.value),
    stats: Array.from(document.querySelectorAll("#ssa-stat-rows > div")).map((row) => ({
      key: row.querySelector("select").value,
      min: parseInt(row.querySelector("input").value, 10) || 0,
    })),
    honey_limit: parseInt(document.getElementById("ssa-honey-limit").value, 10) || 0,
    safety: document.getElementById("ssa-safety").checked,
    wait_for_command: document.getElementById("ssa-wait-for-command").checked,
    manual_review: document.getElementById("ssa-manual-review").checked,
  };
}

function renderSsaRollerStatus(status) {
  if (!status) return;
  const set = (id, text) => {
    const element = document.getElementById(id);
    if (element) element.textContent = text;
  };
  toolStates.ssaRoller = status;
  showToolRunning("ssa-roller-", status.running);
  set("ssa-roller-state", toolStateText(status.state));
  set("ssa-roller-rolls", status.rolls ?? 0);
  set("ssa-roller-honey", `${status.honey_spent_b ?? 0}b`);
  set("ssa-roller-message", status.message || "Ready");
  set("ssa-roller-last-text", status.last_detected_text || "None");
  const lastText = document.getElementById("ssa-roller-last-text");
  if (lastText) lastText.parentElement.title = lastText.textContent;
}

async function refreshSsaRollerStatus() {
  try {
    renderSsaRollerStatus(await eel.getSsaRollerStatus()());
  } catch (error) {
    console.error("Failed to refresh SSA Roller status:", error);
  }
}

async function startSsaRollerTool() {
  try {
    const result = await eel.startSsaRollerTool(getSsaRollerConfig())();
    const message = document.getElementById("ssa-roller-message");
    if (message && result && result.message) message.textContent = result.message;
    if (result?.ok) await refreshSsaRollerStatus();
  } catch (error) {
    console.error("Failed to start SSA Roller tool:", error);
  }
}

async function stopSsaRollerTool() {
  try {
    await eel.stopSsaRollerTool()();
    await refreshSsaRollerStatus();
  } catch (error) {
    console.error("Failed to stop SSA Roller tool:", error);
  }
}

function initializeSsaRollerTool() {
  const mainSelect = document.getElementById("ssa-main-passive");
  if (!mainSelect || mainSelect.options.length) return;

  const passiveOptions = Object.entries(SSA_PASSIVES);
  mainSelect.innerHTML = passiveOptions.map(([key, label]) => `<option value="${key}">${label}</option>`).join("");
  document.getElementById("ssa-side-passives").innerHTML = passiveOptions
    .map(
      ([key, label]) =>
        `<label class="tool-chip"><input type="checkbox" value="${key}" disabled><span>${label}</span></label>`
    )
    .join("");

  const statOptions =
    `<option value="">None</option>` +
    Object.entries(SSA_STATS).map(([key, [label]]) => `<option value="${key}">${label}</option>`).join("");
  const rows = [];
  for (let i = 0; i < SSA_STAT_ROWS; i += 1) {
    rows.push(`
      <div>
        <select class="textbox tool-select" aria-label="Stat ${i + 1}">${statOptions}</select>
        <input class="textbox" type="number" min="0" step="1" placeholder="Min %" aria-label="Stat ${i + 1} minimum %">
      </div>`);
  }
  document.getElementById("ssa-stat-rows").innerHTML = rows.join("");
  document.querySelectorAll("#ssa-stat-rows > div").forEach((row) => {
    const select = row.querySelector("select");
    select.addEventListener("change", () => updateSsaMinPlaceholder(row));
  });

  mainSelect.addEventListener("change", updateSsaSidePassives);
  document.getElementById("ssa-double-passive").addEventListener("change", updateSsaSidePassives);
  updateSsaSidePassives();
  restoreSsaRollerSettings();
  document.getElementById("tools-ssa-roller-tab").addEventListener("change", saveSsaRollerSettings);

  refreshSsaRollerStatus();
}

function buffItem(slot) {
  const field = document.getElementById(`hotbar_buff_tool_slot${slot}_item`);
  return field && boostHotbarItems.find(item => item.every && item.value === getDropdownValue(field));
}

function refreshBuffItems() {
  for (let slot = 1; slot <= 7; slot++) {
    const button = document.getElementById(`apply-buff-${slot}`);
    if (!button) continue;
    const menu = document.querySelector(`#hotbar_buff_tool_slot${slot}_item .select-menu`);
    if (menu && !menu.querySelector("input")) {
      const search = document.createElement("input");
      search.type = "search";
      search.className = "textbox";
      search.placeholder = "Search items";
      search.setAttribute("aria-label", `Search items for slot ${slot}`);
      search.style.width = "100%";
      search.onclick = event => event.stopPropagation();
      // Enter would submit the form, which reloads the page and stops the running tools
      search.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
      search.oninput = () => {
        for (const option of menu.querySelectorAll(".option")) {
          option.style.display = option.dataset.value.includes(search.value.trim().toLowerCase()) ? "" : "none";
        }
      };
      menu.prepend(search);
      menu.closest(".custom-select").querySelector(".select-area").addEventListener("click", () => {
        search.value = "";
        search.oninput();
        menu.scrollTop = 0;
      });
    }
    const item = buffItem(slot);
    button.disabled = !item;
    button.textContent = item ? `Apply ${item.every} ${item.unit}` : "Apply";
  }
  updateHotbarBuffSlots();
}

async function pickBuffItem(field) {
  const row = field.closest("form");
  row.inert = true;
  try {
    await saveSetting(field, "profile");
    refreshBuffItems();
  } finally {
    row.inert = false;
  }
}

async function applyBuffPreset(slot) {
  const item = buffItem(slot);
  const panel = document.getElementById(`hotbar-buff-tool-slot-${slot}-panel`);
  if (!item || panel.inert || panel.querySelector("form[inert]")) return;
  const prefix = `hotbar_buff_tool_slot${slot}_`;
  panel.inert = true;
  try {
    const profile = await eel.getCurrentProfile()();
    await eel.saveDictProfileSettings({
      [prefix + "presses"]: 1,
      [prefix + "use_every_format"]: item.unit,
      [prefix + "use_every_value"]: item.every,
    }, profile)();
    if (profile === await eel.getCurrentProfile()()) {
      document.getElementById(prefix + "presses").value = 1;
      setDropdownValue(document.getElementById(prefix + "use_every_format"), item.unit);
      document.getElementById(prefix + "use_every_value").value = item.every;
      updateHotbarBuffSlots();
    }
  } catch (error) {
    await rejectSettingChange(prefix + "item", error?.errorText || String(error));
  } finally {
    panel.inert = false;
  }
}

function renderHotbarBuffStatus(status) {
  if (!status) return;

  const state = document.getElementById("hotbar-buff-state");
  const lastSlot = document.getElementById("hotbar-buff-last-slot");
  const message = document.getElementById("hotbar-buff-message");
  const pauseButton = document.getElementById("hotbar-buff-pause");

  toolStates.hotbarBuff = status;
  showToolRunning("hotbar-buff-", status.running);
  if (pauseButton) {
    pauseButton.firstElementChild.textContent = status.state === "paused" ? "Resume" : "Pause";
    pauseButton.style.display = status.running || status.state === "paused" ? "" : "none";
  }
  if (state) state.textContent = toolStateText(status.state);
  if (lastSlot) lastSlot.textContent = status.last_slot ? `Slot ${status.last_slot}` : "None";
  if (message) message.textContent = status.message || "Ready";
  updateHotbarBuffSlots();
}

async function refreshHotbarBuffStatus() {
  try {
    const status = await eel.getHotbarBuffStatus()();
    renderHotbarBuffStatus(status);
  } catch (error) {
    console.error("Failed to refresh hotbar buff status:", error);
  }
}

async function startHotbarBuffTool() {
  await runToolCall("startHotbarBuffTool", "hotbar-buff-message", refreshHotbarBuffStatus, "Failed to start hotbar buff tool:");
}

async function stopHotbarBuffTool() {
  await runToolCall("stopHotbarBuffTool", "hotbar-buff-message", refreshHotbarBuffStatus, "Failed to stop hotbar buff tool:");
}

let boostTrackerError = ""; // why the window didn't open, kept until the next button press

async function refreshBoostTrackerStatus() {
  try {
    const status = await eel.getBoostTracker()();
    toolStates.boostTracker = status;
    showToolRunning("boost-tracker-", status.running);
    const count = status.buffs.length;
    document.getElementById("boost-tracker-message").textContent =
      boostTrackerError ? boostTrackerError
        : status.state === "off" ? status.reason
        : status.state === "starting" ? "Starting…"
          : status.state === "unreadable" ? `Can't read the buff bar. ${status.reason}`
            : `Reading. ${count} tracked buff${count === 1 ? "" : "s"} up.`;
  } catch (error) {
    console.error("Failed to refresh Boost Tracker status:", error);
  }
}

async function startBoostTrackerTool() {
  try {
    const result = await eel.startBoostTracker()();
    boostTrackerError = result.ok ? "" : result.message;
    await refreshBoostTrackerStatus();
  } catch (error) {
    console.error("Failed to start the Boost Tracker:", error);
  }
}

async function stopBoostTrackerTool() {
  boostTrackerError = "";
  await runToolCall("stopBoostTracker", "boost-tracker-message", refreshBoostTrackerStatus, "Failed to stop the Boost Tracker:");
}

async function openBoostTrackerWindow() {
  const result = await eel.openBoostWindow()();
  boostTrackerError = result.ok ? "" : result.message;
  await refreshBoostTrackerStatus();
}

async function toggleHotbarBuffPause() {
  try {
    await eel.toggleHotbarBuffPause()();
    await refreshHotbarBuffStatus();
  } catch (error) {
    console.error("Failed to pause hotbar buff tool:", error);
  }
}

// Draw the hotbar with this tool's timers, counting down while it runs. A slot without an item preset shows
// the item set for the hotbar in Boost.
function updateHotbarBuffSlots() {
  for (const slot of slotArray) {
    const button = document.getElementById(`hotbar-buff-tool-slot-${slot}`);
    if (!button) return;
    const dropdown = document.getElementById(`hotbar${slot}_item`);
    const fromInventory = document.getElementById(`hotbar${slot}_from_inventory`)?.checked;
    const sprinkler = timersSkipSlot(slot);
    const itemValue = sprinkler ? sprinklerItem : dropdown && !fromInventory && getDropdownValue(dropdown);
    const item = (!sprinkler && buffItem(slot)) || boostHotbarItems.find((x) => x.value === itemValue);
    document.getElementById(`hotbar-buff-tool-slot-${slot}-panel`).classList.toggle("sprinkler-slot", sprinkler);
    const on = !sprinkler && document.getElementById(`hotbar_buff_tool_slot${slot}_enabled`).checked;
    const every = document.getElementById(`hotbar_buff_tool_slot${slot}_use_every_value`).value;
    const unit = getDropdownValue(document.getElementById(`hotbar_buff_tool_slot${slot}_use_every_format`)).charAt(0);
    const live = on && toolStates.hotbarBuff?.running && toolStates.hotbarBuff.slots?.find((x) => x.slot === slot);
    const presses = live && `${live.presses} ${live.presses === 1 ? "press" : "presses"}`;
    const text = sprinkler ? "Never used" : live ? (live.buffs ? "Needs buffs" : presses) : on ? "On" : "Off";
    const timer = live ? (live.remaining > 0 ? live.remaining > 120 ? `${Math.ceil(live.remaining / 60)}m` : `${Math.ceil(live.remaining)}s` : "Due") : on ? `${every}${unit}` : "";
    drawGameSlot(button, slot, item, item ? item.name : `Slot ${slot}`, text, timer, !on);
  }
}

function initializeHotbarBuffTool() {
  refreshHotbarBuffStatus();
  updateHotbarBuffSlots();
  switchHotbarBuffToolSlot(1);
}

// Alarms. The list is kept in the profile's `alarms` setting; the backend counts down and alerts.
const ALARM_UNITS = [
  ["hrs", 3600],
  ["mins", 60],
  ["secs", 1],
];
let alarmList = [];
// True once the current profile's alarms have been read. Until then nothing is saved, so a failed
// read can't write another profile's list over them.
let alarmsLoaded = false;
// Numbers each read, so only the newest one fills the list.
let alarmRestoreId = 0;
let alarmRestoring = false;

// The profile the list was read from. The backend refuses the save if another profile is active
// by then, which covers a switch the page didn't start.
let alarmProfile = "";

function saveAlarms() {
  if (!alarmsLoaded || !window.eel || typeof eel.saveAlarmList !== "function") return;
  eel.saveAlarmList(alarmProfile, alarmList)().then(
    (saved) => {
      if (saved) return;
      // Another profile is active now, so this edit was not saved. Show that profile's alarms instead.
      alarmsLoaded = false;
      document.getElementById("alarm-rows").textContent = "The profile changed, so that edit wasn't saved. Loading its alarms.";
      restoreAlarms();
    },
    (error) => console.error("Failed to save alarms:", error)
  );
}

function formatAlarmTime(seconds) {
  const total = Math.max(0, Math.ceil(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (value) => String(value).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

function alarmRow(id) {
  return Array.from(document.querySelectorAll("#alarm-rows > [data-alarm-id]")).find((row) => row.dataset.alarmId === id);
}

function alarmSwitch(field, name, on) {
  return `<label class="alarm-option">
              <span class="checkbox-container switch"><input type="checkbox" role="switch" data-field="${field}"${on ? " checked" : ""}><span class="checkmark"></span></span>
              ${name}
            </label>`;
}

// Rows are built as HTML. A profile can be imported, so none of its text is trusted.
function renderAlarmRows() {
  document.getElementById("alarm-rows").innerHTML = alarmList
    .map((alarm, index) => {
      // show the duration in the largest unit that divides it evenly
      const [unit, size] = ALARM_UNITS.find(([, size]) => alarm.duration % size === 0) || ALARM_UNITS[2];
      const unitOptions = ALARM_UNITS.map(
        ([name]) => `<option value="${name}"${name === unit ? " selected" : ""}>${name[0].toUpperCase() + name.slice(1)}</option>`
      ).join("");
      const alertOptions = ["sound", "voice", "off"]
        .map((name) => `<option value="${name}"${name === alarm.alert ? " selected" : ""}>${name[0].toUpperCase() + name.slice(1)}</option>`)
        .join("");
      return `
        <div data-alarm-id="${escapeHtml(alarm.id)}" class="alarm-row">
          <div>
            <input class="textbox alarm-name" data-field="name" type="text" maxlength="40" value="${escapeHtml(alarm.name ?? "Alarm")}" aria-label="Alarm name">
            <strong class="alarm-time"></strong>
            <button type="button" class="purple-button alarm-silence" data-action="silence" style="display:none;">Silence</button>
            <button type="button" class="purple-button alarm-toggle" data-action="toggle">Start</button>
            <button type="button" class="bar-button" data-action="reset">Reset</button>
            <button type="button" class="bar-button alarm-delete" data-action="delete" title="Delete this alarm" aria-label="Delete this alarm">
              <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13" /></svg>
            </button>
          </div>
          <div>
            <input class="textbox alarm-duration" data-field="duration" type="number" min="1" step="any" value="${alarm.duration / size}" aria-label="Alarm time">
            <select class="textbox tool-select" data-field="unit" aria-label="Alarm time unit">${unitOptions}</select>
            <select class="textbox tool-select" data-field="alert" aria-label="Alert">${alertOptions}</select>
            ${alarmSwitch("repeat", "Repeat", alarm.repeat)}
            ${alarmSwitch("start_with_macro", "Start with macro", alarm.start_with_macro)}
            <span class="alarm-hotkey">Hotkey ${buildInput(`alarm-keybind-${index}`, { name: "keybind", triggerFunction: "saveAlarmKeybind(this)", length: 8 })}</span>
          </div>
        </div>`;
    })
    .join("");

  alarmList.forEach((alarm, index) => {
    const keybind = document.getElementById(`alarm-keybind-${index}`);
    keybind.dataset.keybind = alarm.keybind || "";
    if (alarm.keybind) keybind.querySelector(".keybind-display").textContent = keybindDisplayText(alarm.keybind);
  });
  refreshAlarmStatus();
}

function addAlarm() {
  if (!alarmsLoaded) return;
  alarmList.push({
    id: Date.now().toString(36) + Math.random().toString(36).slice(2, 8),
    name: "Alarm",
    duration: 60,
    repeat: false,
    alert: "sound",
    keybind: "",
    start_with_macro: false,
  });
  saveAlarms();
  renderAlarmRows();
}

function deleteAlarm(id) {
  if (!alarmsLoaded) return;
  alarmList = alarmList.filter((alarm) => alarm.id !== id);
  saveAlarms();
  renderAlarmRows();
}

function saveAlarmKeybind(element) {
  const alarm = alarmList.find((entry) => entry.id === element.closest("[data-alarm-id]").dataset.alarmId);
  if (!alarm) return;
  alarm.keybind = element.dataset.keybind || "";
  saveAlarms();
}

// Copy a row's inputs into its alarm and save.
function onAlarmEdited(row) {
  const alarm = alarmList.find((entry) => entry.id === row.dataset.alarmId);
  if (!alarm) return;
  const field = (name) => row.querySelector(`[data-field="${name}"]`);
  const size = ALARM_UNITS.find(([name]) => name === field("unit").value)[1];
  alarm.name = field("name").value.trim() || "Alarm";
  alarm.duration = Math.max(1, Math.round((parseFloat(field("duration").value) || 0) * size));
  alarm.alert = field("alert").value;
  alarm.repeat = field("repeat").checked;
  alarm.start_with_macro = field("start_with_macro").checked;
  saveAlarms();
}

async function callAlarm(name, id) {
  try {
    await eel[name](id)();
    await refreshAlarmStatus();
  } catch (error) {
    console.error(`Failed to ${name}:`, error);
  }
}

function runAlarmAction(action, id) {
  if (action === "delete") return deleteAlarm(id);
  if (action === "reset") return callAlarm("resetAlarm", id);
  if (action === "silence") return callAlarm("silenceAlarm", id);
  const running = alarmRow(id)?.querySelector(".alarm-toggle").textContent === "Pause";
  return callAlarm(running ? "pauseAlarm" : "startAlarm", id);
}

async function refreshAlarmStatus() {
  // A read that failed is tried again here, once a second while the page is open.
  if (!alarmsLoaded) {
    if (!alarmRestoring) restoreAlarms();
    return;
  }
  try {
    toolStates.alarms = await eel.getAlarmStatus()();
    for (const status of toolStates.alarms) {
      const row = alarmRow(status.id);
      if (!row) continue;
      row.querySelector(".alarm-time").textContent = status.alerting ? "ALARM!" : formatAlarmTime(status.remaining);
      const toggle = row.querySelector(".alarm-toggle");
      toggle.textContent = status.running ? "Pause" : "Start";
      toggle.classList.toggle("purple-button", !status.running);
      toggle.classList.toggle("bar-button", status.running);
      row.querySelector(".alarm-silence").style.display = status.alerting ? "" : "none";
      row.classList.toggle("active", status.running || status.alerting);
    }
  } catch (error) {
    console.error("Failed to refresh alarms:", error);
  }
}

// Also runs when the profile changes, since each profile has its own alarms.
async function restoreAlarms() {
  const rows = document.getElementById("alarm-rows");
  if (!rows) return;
  const request = ++alarmRestoreId;
  alarmsLoaded = false;
  // The rows can't be edited while the read is pending, so no edit is lost when it replaces the list.
  rows.inert = true;
  alarmRestoring = true;
  let saved;
  let profile;
  try {
    profile = await eel.getCurrentProfile()();
    saved = (await loadAllSettings()).alarms;
    // A switch in the middle of the read would pair one profile's alarms with another's name.
    if (profile !== (await eel.getCurrentProfile()())) throw new Error("Profile changed while reading alarms");
  } catch (error) {
    console.error("Failed to load alarms:", error);
    if (request === alarmRestoreId) {
      alarmRestoring = false;
      rows.textContent = "Could not load this account's alarms. Trying again.";
    }
    return;
  }
  if (request !== alarmRestoreId) return;
  alarmRestoring = false;
  // An imported profile can hold anything, so keep only entries that can be shown.
  alarmList = (Array.isArray(saved) ? saved : [])
    .filter((alarm) => alarm && typeof alarm === "object" && typeof alarm.id === "string" && alarm.id && Number.isFinite(alarm.duration) && alarm.duration > 0)
    .map((alarm) => ({
      ...alarm,
      name: typeof alarm.name === "string" ? alarm.name : "Alarm",
      keybind: typeof alarm.keybind === "string" ? alarm.keybind : "",
    }));
  alarmProfile = profile;
  alarmsLoaded = true;
  try {
    renderAlarmRows();
  } catch (error) {
    // Stay locked and try again from the status poll rather than showing half a list.
    console.error("Failed to show alarms:", error);
    alarmsLoaded = false;
    rows.textContent = "Could not show this account's alarms. Trying again.";
    return;
  }
  rows.inert = false;
}

function initializeAlarms() {
  const panel = document.getElementById("tools-alarms-tab");
  if (!panel || panel.dataset.ready) return;
  panel.dataset.ready = "true";
  panel.addEventListener("change", (event) => {
    const row = event.target.closest("[data-alarm-id]");
    if (row && event.target.dataset.field) onAlarmEdited(row);
  });
  panel.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    const row = button && button.closest("[data-alarm-id]");
    if (row) runAlarmAction(button.dataset.action, row.dataset.alarmId);
  });
  restoreAlarms();
}

function switchHotbarBuffToolSlot(slot) {
  switchHotbarSlot("hotbar-buff-tool", `hotbar-buff-tool-slot-${slot}`, `hotbar-buff-tool-slot-${slot}-panel`);
  document.querySelector("#tools-hotbar-buff-tab .split-settings").scrollTo(0, 0);
}

let serverListRequested = false;
let serverListKey = "";

function serverListOrder() {
  return document.getElementById("server-list-order").value;
}

function renderServerList(servers) {
  const key = JSON.stringify(servers);
  if (key === serverListKey) return;
  serverListKey = key;
  const rows = servers.map((server) => {
    const row = document.createElement("li");
    const hives = document.createElement("span");
    hives.className = "server-hives";
    hives.setAttribute("aria-hidden", "true");
    for (let slot = 0; slot < server.maxPlayers; slot++) {
      const hive = document.createElement("i");
      if (slot < server.playing) hive.className = "taken";
      hives.appendChild(hive);
    }
    const players = document.createElement("span");
    players.textContent = `${server.playing} of ${server.maxPlayers} players`;
    const detail = document.createElement("span");
    detail.className = "server-detail";
    const notes = { failed: "Couldn't join", visited: "Visited" };
    detail.textContent = [notes[server.note], server.ping === null ? "" : `${Math.round(server.ping)} ms`]
      .filter(Boolean)
      .join(", ");
    row.append(hives, players, detail);
    return row;
  });
  document.getElementById("server-list").replaceChildren(...rows);
}

function renderServerHopState(state) {
  toolStates.serverHop = state;
  const busy = state.hopping || state.macroRunning;
  document.getElementById("server-hop-warning").style.display = state.macroRunning ? "" : "none";
  for (const id of ["server-hop-emptiest", "server-hop-fullest", "server-hop-night"]) {
    const button = document.getElementById(id);
    button.style.display = state.hopping ? "none" : "";
    button.disabled = busy;
  }
  document.getElementById("server-hop-stop").style.display = state.hopping ? "" : "none";
  const message = document.getElementById("server-hop-message");
  if (state.paused) message.textContent = "Paused. Resume to keep hopping.";
  else if (state.hopping) message.textContent = state.progress || "Starting";
  else if (state.progress) message.textContent = state.progress;
  else if (message.dataset.hopping === "true") message.textContent = "Stopped";
  message.dataset.hopping = String(state.hopping);

  renderServerList(state.servers);
  document.getElementById("server-list-refresh").disabled = state.loading;
  document.getElementById("server-list-more").style.display = state.hasMore ? "" : "none";
  document.getElementById("server-list-more").disabled = state.loading;
  let status = "";
  if (state.loading) status = "Loading servers";
  else if (state.error) status = state.retryIn ? `${state.error}. Try again in ${state.retryIn}s.` : `${state.error}.`;
  else if (state.age === null) status = "Press Refresh to load servers.";
  else if (!state.servers.length) status = "No public servers with room were listed. Refresh in a moment.";
  else status = `${state.servers.length} servers, updated ${state.age}s ago`;
  document.getElementById("server-list-status").textContent = status;
}

async function refreshServerHopStatus() {
  let load = false;
  updateSubSettings();
  try {
    const order = serverListOrder();
    // the first look at the page loads the list; its card only needs the state
    load = !serverListRequested && !!document.getElementById("tools-server-hop-tab").offsetParent;
    if (load) serverListRequested = true;
    const state = load ? await eel.refreshServerList(order)() : await eel.getServerHopState(order)();
    if (order === serverListOrder()) renderServerHopState(state);
  } catch (error) {
    if (load) serverListRequested = false;
    console.error("Failed to read Server Hop status:", error);
  }
}

async function refreshServerListTool(more = false) {
  renderServerHopState(await eel.refreshServerList(serverListOrder(), more)());
}

async function saveServerHopOption(element) {
  if (element.id === "server_hop_limit") {
    element.value = Math.min(100, Math.max(1, parseInt(element.value, 10) || 10));
  }
  const value = element.type === "checkbox" ? element.checked : Number(element.value);
  await eel.saveGeneralSetting(element.id, value)();
  await refreshServerHopStatus();
}

async function startServerHopTool(order) {
  await showHopStart(await eel.startServerHopTool(order)());
}

async function startNightHopTool() {
  await showHopStart(await eel.startNightHopTool()());
}

async function showHopStart(result) {
  await refreshServerHopStatus();
  if (!result.ok) document.getElementById("server-hop-message").textContent = result.message;
}

async function stopServerHopTool() {
  await eel.stop()();
  await refreshServerHopStatus();
}

let patternResultsKey = "";
let patternResultsRequest = 0;
let comparePatternList = [];

async function initializeComparePatterns() {
  const settings = await loadAllSettings();
  const field = (settings.fields || [])[0];
  if (field) setDropdownValue(document.getElementById("compare-patterns-field"), field.replaceAll("_", " "));
  await loadComparePatternChoices();
  loadInputs({
    compare_patterns: settings.compare_patterns,
    compare_patterns_mode: settings.compare_patterns_mode,
    compare_patterns_candidates: settings.compare_patterns_candidates,
  });
}

//patterns hidden in Config are left out, except the ones already chosen
async function loadComparePatternChoices() {
  const settings = await loadAllSettings();
  const chosen = settings.compare_patterns_candidates || [];
  const hidden = settings.hidden_patterns || [];
  comparePatternList = ((await eel.getPatterns()()) || []).filter((pattern) => pattern.type === "py");
  setDropdownData("compare_patterns_candidates", comparePatternList.filter((pattern) => {
    const value = pattern.value.toLowerCase();
    return !hidden.includes(value) || chosen.includes(value);
  }));
  setDropdownValue(document.getElementById("compare_patterns_candidates"), chosen);
}

async function refreshPatternResults() {
  const field = getInputValue("compare-patterns-field");
  const request = ++patternResultsRequest;
  const box = document.getElementById("pattern-results");
  let rows;
  try {
    rows = (await eel.getPatternResults(field)()) || [];
  } catch (error) {
    if (request !== patternResultsRequest || field !== getInputValue("compare-patterns-field")) return;
    patternResultsKey = "";
    const message = document.createElement("p");
    message.textContent = `Could not load the pattern results: ${error?.errorText || error}`;
    box.replaceChildren(message);
    return;
  }
  //a newer request, or another field, replaced this one while it loaded
  if (request !== patternResultsRequest || field !== getInputValue("compare-patterns-field")) return;
  const labels = new Map(comparePatternList.map((pattern) => [pattern.value.toLowerCase(), pattern.label]));
  const key = JSON.stringify([field, rows, [...labels]]);
  if (key === patternResultsKey) return;
  patternResultsKey = key;
  if (!rows.length) {
    const message = document.createElement("p");
    message.textContent = "No trips recorded in this field yet. A trip counts when it starts at the hive with an empty bag, ends on its time or backpack limit and turns the pollen into honey. Resetting empties the bag without making honey, so trips that reset on the way home don't count.";
    box.replaceChildren(message);
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "bond-calc-table-wrap";
  const table = document.createElement("table");
  table.className = "bond-calc-table";
  const header = table.createTHead().insertRow();
  for (const title of ["Pattern", "Size", "Width", "Honey per minute", "Trip length", "Trips"]) {
    const cell = document.createElement("th");
    cell.textContent = title;
    header.appendChild(cell);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const value of [labels.get(row.pattern) || row.pattern, String(row.size).toUpperCase(), row.width,
      formatCompactHoney(row.honey_per_minute), `${row.minutes} min`, row.trips]) {
      line.insertCell().textContent = String(value);
    }
  }
  wrap.appendChild(table);
  const clear = document.createElement("button");
  clear.id = "clear-pattern-results";
  clear.className = "bar-button";
  clear.textContent = "Clear Results";
  box.replaceChildren(wrap, clear);
}

async function clearPatternResults() {
  const field = getInputValue("compare-patterns-field");
  if (!confirm(`Clear every pattern result for ${field}?`)) return;
  try {
    await eel.clearPatternResults(field)();
  } catch (error) {
    alert(`The results were not cleared: ${error?.errorText || error}`);
  }
  refreshPatternResults();
}

const FINDER_PAGE_SIZE = 25;
const serverFinder = { servers: [], version: null, started: false, starting: false, joining: false, open: "", shown: FINDER_PAGE_SIZE, busy: false, loading: false, error: "", message: "", messageHolds: null, messageServer: "", filterKey: null, saved: [], profile: "" };

function finderElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

const FINDER_SPRINKLERS = ["Basic Sprinkler", "Silver Soakers", "Golden Gushers", "Diamond Drenchers", "Supreme Saturator"];
const FINDER_BEE_KINDS = ["buoyant", "tadpole", "fuzzy"];
// each hive colour is shown by its endgame tool. Mixed hives have none, so they get the Petal Wand
const FINDER_HIVE_ICONS = { Blue: "stickers/tide-popper", Red: "stickers/dark-scythe", White: "stickers/gummyballer", Mixed: "stickers/petal-wand" };
const FINDER_PASSIVE_ICONS = {
  "Pop Star": "icons/pop_star", "Gummy Star": "icons/gummy_star", "Scorching Star": "icons/scorching_star",
  "Guiding Star": "icons/guiding_star", "Star Shower": "items/star_shower", "Star Saw": "icons/star_saw",
};

function finderOption(icon, name, value = name) {
  return { value, label: `<img src="./assets/${icon}.png" class="icon-img" alt="">${escapeHtml(name)}` };
}

function buildFinderDropdowns() {
  const options = (icons) => Object.entries(icons).map(([name, icon]) => finderOption(icon, name));
  const passives = [{ value: "", label: "None" }, ...options(FINDER_PASSIVE_ICONS)];
  const picks = {
    server_finder_hive_color: { length: 8, data: [{ value: "any", label: "Any" }, ...options(FINDER_HIVE_ICONS)], triggerFunction: "saveServerFinderFilter(this)" },
    "server-finder-field": { length: 10.5, data: [{ value: "", label: "Any" }], triggerFunction: "renderServerFinder()" },
    "server-finder-profile-color": { length: 8, data: [{ value: "any", label: "Not set" }, ...options(FINDER_HIVE_ICONS)] },
    "server-finder-sprinkler": {
      length: 13.5,
      data: [{ value: "", label: "Not set" }, ...FINDER_SPRINKLERS.map((name, i) => finderOption(`icons/${name.toLowerCase().replace(" ", "_")}`, name, String(i + 1)))],
    },
    "server-finder-ssa": { length: 10, data: [{ value: "", label: "Not set" }, finderOption("icons/supreme_star_amulet", "I have one", "yes"), { value: "no", label: "I don't" }] },
    "server-finder-passive-1": { length: 11, data: passives },
    "server-finder-passive-2": { length: 11, data: passives },
  };
  for (const [id, type] of Object.entries(picks)) {
    const box = document.querySelector(`[data-pick="${id}"]`);
    const label = escapeHtml(box.textContent);
    const title = finderElement("span", "", box.textContent);
    box.textContent = "";
    box.appendChild(title);
    box.insertAdjacentHTML("beforeend", buildInput(id, { name: "dropdown", triggerFunction: "", label, ...type }));
    setDropdownValue(document.getElementById(id), "");
  }
}

// dropdowns keep their values in lower case, so a name is read from its label ("Pop Star")
function finderValue(id) {
  const element = document.getElementById(id);
  if (!element.classList.contains("custom-select")) return element.value;
  const value = getDropdownValue(element);
  const label = element.querySelector(".value").textContent.trim();
  return value !== "any" && label.toLowerCase() === value ? label : value;
}

function setFinderValue(id, value) {
  const element = document.getElementById(id);
  if (element.classList.contains("custom-select")) setDropdownValue(element, value);
  else element.value = value;
}

function finderGearInputs() {
  return ["sprinkler", "ssa", "passive-1", "passive-2", "windy",
    ...FINDER_BEE_KINDS.flatMap((kind) => [kind, `${kind}-gifted`])];
}

// blank, or 0 for bees and level, means the player hasn't said
function finderProfile() {
  const value = finderValue;
  const gear = cachedSettings.server_finder_gear || {};
  const amount = (name) => (gear[name] === undefined ? null : Number(gear[name]));
  const bees = {};
  for (const kind of FINDER_BEE_KINDS) bees[kind] = { count: amount(kind), gifted: amount(`${kind}-gifted`) };
  bees.windy = { count: amount("windy"), gifted: null };
  return {
    color: value("server_finder_hive_color") === "any" ? "" : value("server_finder_hive_color"),
    bees: Number(value("server_finder_bees")) || null,
    level: Number(value("server_finder_level")) || null,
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
  // gifted bees are part of the total, so either number can settle a rule about the other
  const checkBees = ({ count, gifted }, name, need, needGifted) => {
    if (count !== null || gifted === null || gifted < need) atLeast(count, need, `${need} ${name}`);
    const settled = count !== null && (gifted === null ? count < needGifted : gifted > count);
    atLeast(settled ? count : gifted, needGifted, `${needGifted} gifted ${name}`);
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
  // passives come from the amulet
  const ssa = profile.ssa || (profile.passives.length ? "yes" : "");
  if (server.ssa && ssa !== "yes") (ssa ? missing : unknown).push("Supreme Star Amulet");
  if (server.passive && (profile.ssa === "no" || !profile.passives.includes(server.passive))) {
    (profile.passives.length || profile.ssa === "no" ? missing : unknown).push(server.passive);
  }
  for (const rule of server.beeRules) {
    const name = rule.name.replace(/ Bee$/, "");
    const key = name.toLowerCase(); // from the website, so it must not match a built-in name
    const have = Object.prototype.hasOwnProperty.call(profile.beeCounts, key) ? profile.beeCounts[key] : { count: null, gifted: null };
    if (rule.banned) {
      const total = have.count === null ? have.gifted || null : have.count;
      if (total === null) unknown.push(`no ${name}`);
      else if (total > 0) missing.push(`no ${name}`);
    } else {
      checkBees(have, name, rule.count, rule.gifted);
    }
  }
  for (const [kind, need] of Object.entries(server.giftedRules)) {
    const name = kind[0].toUpperCase() + kind.slice(1);
    checkBees(profile.beeCounts[kind], name, 0, need);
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
  const value = finderValue;
  const color = value("server_finder_hive_color");
  const field = value("server-finder-field");
  const region = value("server-finder-region");
  const bees = Number(value("server_finder_bees"));
  const level = Number(value("server_finder_level"));
  const profile = finderProfile();
  const hasProfile = finderProfileIsSet(profile);
  const qualifyOnly = hasProfile && document.getElementById("server-finder-qualify").checked;
  const rank = (server) => ({ qualify: 0, unknown: 1, missing: 2 })[finderVerdict(finderCheck(server, profile)).kind];
  const noSsa = document.getElementById("server-finder-no-ssa").checked;
  return serverFinder.servers
    .filter((server) =>
      (color === "any" || server.hiveColor === color || server.hiveColor === "Any") &&
      (!field || server.field === field || server.field === "Any") &&
      (!region || server.region === region) &&
      (!bees || server.bees <= bees) &&
      (!level || server.level <= level) &&
      (!qualifyOnly || !finderCheck(server, profile).missing.length) &&
      (!noSsa || (!server.ssa && !server.passive)) && // passives come from the amulet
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

function finderDetails(server) {
  const panel = finderElement("div", "server-finder-details");
  const facts = document.createElement("dl");
  const gear = [server.sprinkler, server.ssa ? (server.passive ? `SSA with ${server.passive}` : "Supreme Star Amulet") : server.passive];
  for (const [label, items] of [
    ["Made for", [server.type === "Macro" ? "" : server.type]],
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

  const actions = finderElement("div", "server-hop-actions");
  const button = (action, text, className, onClick, disabled = false) => {
    const element = finderElement("button", className, text);
    element.dataset.action = action;
    element.type = "button";
    element.disabled = disabled;
    element.addEventListener("click", onClick);
    actions.append(element);
  };
  const isMain = serverFinder.saved[0] === server.target;
  const isBackup = serverFinder.saved.slice(1).includes(server.target);
  button("use", isMain ? "In use" : "Use this server", "purple-button", () => saveFinderLink(server), isMain);
  if (!isMain) {
    button("backup", isBackup ? "Saved as backup" : "Add as backup", "bar-button", () => saveFinderLink(server, true), isBackup);
  }
  const cannotJoin = server.hives === 0;
  button("join", cannotJoin ? "Server full" : "Join now", "bar-button", () => joinFinderServer(server),
    serverFinder.busy || serverFinder.joining || cannotJoin);
  button("report", "Report on the website", "server-finder-link", () => eel.openFinderPage(server.id));
  panel.append(actions);
  if (serverFinder.message && serverFinder.messageServer === server.id) {
    const message = finderElement("p", "server-finder-message", serverFinder.message);
    message.setAttribute("role", "status");
    panel.append(message);
  }
  return panel;
}

function finderFilterKey() {
  return ["server_finder_hive_color", "server-finder-field", "server-finder-region",
    "server_finder_bees", "server_finder_level", "server-finder-no-ssa", "server-finder-qualify"].map((id) => {
      const element = document.getElementById(id);
      return element ? (element.type === "checkbox" ? element.checked : finderValue(id)) : "";
    }).concat(JSON.stringify(cachedSettings.server_finder_gear || {})).join("\u001f");
}

// the field comes from the listing, so only names that have art count
function finderFieldKey(field) {
  const key = field.toLowerCase().replaceAll(" ", "_");
  return Object.prototype.hasOwnProperty.call(FIELD_ICONS, key) ? key : "";
}

function finderFieldCell(field) {
  const name = field === "Any" ? "Any field" : field;
  const cell = finderElement("span", "server-finder-cell", name);
  cell.insertAdjacentHTML("afterbegin", itemIcon(FIELD_ICONS, finderFieldKey(field), name));
  return cell;
}

function finderHiveCell(color) {
  const cell = finderElement("span", "server-finder-cell", color === "Any" ? "Any hive" : color);
  const image = Object.prototype.hasOwnProperty.call(FINDER_HIVE_ICONS, color) ? FINDER_HIVE_ICONS[color] : "";
  const icon = finderElement(image ? "img" : "span", image ? "item-icon" : "quest-color any server-finder-colour");
  if (image) Object.assign(icon, { src: `assets/${image}.png`, alt: "", draggable: false });
  else icon.setAttribute("aria-hidden", "true");
  cell.prepend(icon);
  return cell;
}

// the room depends on the sidebar and text size as well as the window, so a width in the stylesheet can't tell
function layoutFinderList() {
  const list = document.getElementById("server-finder-list");
  if (!list || !list.clientWidth) return;
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
  list.classList.toggle("stacked", list.clientWidth < (list.classList.contains("with-verdict") ? 34 : 30) * rem);
}
window.addEventListener("resize", layoutFinderList);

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
  layoutFinderList();
  document.getElementById("server-finder-qualify-row").style.display = hasProfile ? "" : "none";
  const rows = matches.slice(0, serverFinder.shown).map((server) => {
    const row = document.createElement("li");
    const summary = finderElement("button", "server-finder-row");
    const open = server.id === serverFinder.open;
    summary.type = "button";
    summary.dataset.serverId = server.id;
    summary.setAttribute("aria-expanded", String(open));
    summary.append(
      finderFieldCell(server.field),
      finderHiveCell(server.hiveColor),
      finderElement("span", "", server.region),
      finderElement("span", "", finderNeeds(server)),
      finderElement("span", "server-detail", server.hives === null ? "" : `${server.hives} ${server.hives === 1 ? "hive" : "hives"} open`),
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
  // rebuilding the list would drop keyboard focus, so put it back on the same button, or its row if that button is gone
  const active = list.contains(document.activeElement) ? document.activeElement : null;
  const focused = active?.closest("li")?.firstChild.dataset.serverId;
  list.replaceChildren(...rows);
  if (focused) {
    const row = list.querySelector(`[data-server-id="${focused}"]`);
    const action = active.dataset.action && row?.parentNode.querySelector(`[data-action="${active.dataset.action}"]:not(:disabled)`);
    (action || row)?.focus();
  }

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

function finderOptions(values) {
  return [...new Set(values)].filter((value) => value && value !== "Any").sort();
}

function fillFinderFields(values) {
  const chosen = finderValue("server-finder-field");
  const options = finderOptions(values);
  setDropdownData("server-finder-field", [{ value: "", label: "Any" }, ...options.map((name) => {
    const key = finderFieldKey(name);
    return key ? finderOption(`items/${FIELD_ICONS[key]}`, name) : { value: escapeHtml(name), label: escapeHtml(name) };
  })]);
  setFinderValue("server-finder-field", options.includes(chosen) ? chosen : "");
}

function fillFinderOptions(id, values) {
  const select = document.getElementById(id);
  const chosen = select.value;
  const options = finderOptions(values);
  select.replaceChildren(new Option("Any", ""), ...options.map((value) => new Option(value, value)));
  select.value = options.includes(chosen) ? chosen : "";
}

// holds answers from the macro's state whether the message is still true; without it, it stays until the next action
function setFinderMessage(server, message, holds = null) {
  Object.assign(serverFinder, { message, messageHolds: holds, messageServer: server.id });
}

function applyFinderState(state) {
  if (state.version < serverFinder.version) return; // an earlier poll that answered late
  layoutFinderList();
  const outdated = !!serverFinder.message && !!serverFinder.messageHolds && !serverFinder.messageHolds(state);
  if (outdated) serverFinder.message = "";
  let changed = outdated || state.busy !== serverFinder.busy || state.loading !== serverFinder.loading || state.error !== serverFinder.error ||
    String(state.saved) !== String(serverFinder.saved);
  Object.assign(serverFinder, { busy: state.busy, loading: state.loading, error: state.error, version: state.version, saved: state.saved });
  if (state.servers) {
    serverFinder.servers = state.servers;
    fillFinderFields(state.servers.map((server) => server.field));
    fillFinderOptions("server-finder-region", state.servers.map((server) => server.region));
    changed = true;
  }
  if (changed || finderFilterKey() !== serverFinder.filterKey) renderServerFinder();
}

// hive colour, bees and level are the same settings as the filters on the page
const FINDER_PROFILE_FILTERS = { "profile-color": "server_finder_hive_color", "profile-bees": "server_finder_bees", "profile-level": "server_finder_level" };

let finderProfileOpener = null;

async function openFinderProfile() {
  finderProfileOpener = document.activeElement;
  let settings;
  do { // again if the profile was switched during the read, so its values and name belong together
    serverFinder.profile = await eel.getCurrentProfile()();
    settings = await loadAllSettings();
  } while (serverFinder.profile !== await eel.getCurrentProfile()());
  const gear = settings.server_finder_gear || {};
  for (const name of finderGearInputs()) setFinderValue(`server-finder-${name}`, gear[name] ?? "");
  for (const [name, key] of Object.entries(FINDER_PROFILE_FILTERS)) {
    setFinderValue(`server-finder-${name}`, settings[key] || "");
  }
  const modal = document.getElementById("server-finder-profile");
  modal.style.display = "flex";
  modal.querySelector(".modal-dialog").focus();
}

function closeFinderProfile() {
  document.getElementById("server-finder-profile").style.display = "none";
  finderProfileOpener?.focus();
}

// on the document, because focus can fall back to the page behind while the dialog is open
document.addEventListener("keydown", (event) => {
  const modal = document.getElementById("server-finder-profile");
  if (!modal?.offsetWidth || event.isComposing) return;
  if (event.key === "Escape" && !dropdownOpen) { // with a menu open, Escape only closes the menu
    event.preventDefault();
    closeFinderProfile();
  } else if (event.key === "Tab") {
    const items = [...modal.querySelectorAll("input, button, .select-area")];
    const inside = items.includes(document.activeElement);
    const edge = event.shiftKey ? items[0] : items[items.length - 1];
    if (inside && document.activeElement !== edge) return;
    event.preventDefault();
    if (dropdownOpen) closeAllDropdowns();
    dropdownOpen = false;
    (event.shiftKey ? items[items.length - 1] : items[0]).focus();
  }
}, true);

//saves everything at once to the profile it was read from, so a profile switched from Discord can't get part of it.
//answers with the selected profile's settings, which are another profile's if it was switched meanwhile
async function saveFinderSettings(what, changes, profile) {
  try {
    await eel.saveDictProfileSettings(changes, profile)();
  } catch (error) {
    alert(`${what} was not saved: ${error?.errorText || error}`);
    return null;
  }
  await loadAllSettings();
  return cachedSettings; // the newest read, if this one answered after a profile switch's
}

function saveFinderProfile() {
  return trackSave(saveFinderProfileNow());
}

async function saveFinderProfileNow() {
  const read = (name) => {
    const element = document.getElementById(`server-finder-${name}`);
    if (element.type !== "number" || element.value === "") return finderValue(element.id);
    return String(Math.min(Number(element.max), Math.max(0, parseInt(element.value, 10) || 0)));
  };
  const gear = Object.fromEntries(finderGearInputs().map((name) => [name, read(name)]).filter(([, value]) => value !== ""));
  const filters = Object.fromEntries(Object.entries(FINDER_PROFILE_FILTERS).map(([name, key]) =>
    [key, document.getElementById(key).type === "number" ? Number(read(name)) : read(name)]));
  const settings = await saveFinderSettings("Your game profile", { server_finder_gear: gear, ...filters }, serverFinder.profile);
  if (!settings) return;
  closeFinderProfile();
  for (const key of Object.keys(filters)) setFinderValue(key, settings[key]);
  serverFinder.shown = FINDER_PAGE_SIZE;
  renderServerFinder();
}

async function refreshServerFinderStatus() {
  if (!window.eel || typeof eel.getServerFinderState !== "function") return;
  try {
    if (!serverFinder.started) {
      if (serverFinder.starting) return;
      serverFinder.starting = true;
      try {
        await loadAllSettings();
        await eel.refreshServerFinder()();
        serverFinder.started = true;
        renderServerFinder();
      } finally {
        serverFinder.starting = false;
      }
    }
    applyFinderState(await eel.getServerFinderState(serverFinder.version)());
  } catch (error) {
    console.error("Failed to read Server Finder status:", error);
  }
}

async function refreshServerFinder() {
  await eel.refreshServerFinder()();
  await refreshServerFinderStatus();
}

async function saveServerFinderFilter(element) {
  if (element.type === "number") {
    element.value = Math.min(Number(element.max), Math.max(0, parseInt(element.value, 10) || 0));
  }
  serverFinder.shown = FINDER_PAGE_SIZE;
  renderServerFinder();
  await trackSave(saveSettingValue("general", element.id, element.type === "number" ? Number(element.value) : finderValue(element.id)));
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

// the macro picks the slot, because Config or Discord may have changed the links since the row was drawn
function saveFinderLink(server, backup = false) {
  return trackSave((async () => {
    try {
      let result = await eel.saveFinderLink(server.id, backup)();
      while (result.confirm) {
        if (!confirm("Replace your current private server link with this one?")) return;
        result = await eel.saveFinderLink(server.id, backup, result.confirm)();
      }
      if (result.changes) {
        await loadAllSettings(); // the profile may have been switched during the save
        loadInputs(Object.fromEntries(Object.keys(result.changes).map((key) => [key, cachedSettings[key]])));
      }
      const state = await eel.getServerFinderState(serverFinder.version)();
      setFinderMessage(server, result.message, ({ saved }) => {
        if (result.ok) return (backup ? saved.slice(1) : saved.slice(0, 1)).includes(server.target);
        return result.full ? saved.slice(1).every(Boolean) : String(saved) === String(state.saved);
      });
      applyFinderState(state);
    } catch (error) {
      setFinderMessage(server, String(error?.errorText || error));
    }
    renderServerFinder();
  })());
}

async function joinFinderServer(server) {
  if (serverFinder.joining) return;
  serverFinder.joining = true;
  serverFinder.message = "";
  renderServerFinder();
  try {
    const result = await eel.joinFinderServer(server.id)();
    const opening = result?.ok || result?.joining;
    const holds = opening ? (state) => state.joining : result?.busy ? (state) => state.busy : null;
    setFinderMessage(server, result?.message || "Could not open Roblox.", holds);
    if (opening) serverFinder.busy = true; // the next status check says when it's done
  } catch (error) {
    setFinderMessage(server, String(error?.errorText || error));
  } finally {
    serverFinder.joining = false;
    renderServerFinder();
  }
}

function switchToolsTab(target) {
  openSplitPage("tools", target);
}

//every tool's status refreshes each second while the Tools page is on screen, because the cards show them all
let toolStatusTimer = null;

async function refreshToolStatuses() {
  const finderOpen = !!document.getElementById("tools-server-finder-tab").offsetParent;
  if (!finderOpen) serverFinder.started = false; //opening it again reads the list again
  await Promise.all([
    refreshAutoClickerStatus(),
    refreshHotbarBuffStatus(),
    refreshBoostTrackerStatus(),
    refreshAlarmStatus(),
    refreshAutoGiftedBasicBeeStatus(),
    refreshServerHopStatus(),
    refreshSsaRollerStatus(),
    document.getElementById("tools-compare-patterns-tab").offsetParent && refreshPatternResults(),
    //only read the list once the page is opened
    finderOpen && refreshServerFinderStatus(),
  ]);
  updateToolCards();
}

//call after the main tab or tools subtab changes
function syncToolStatusPollers() {
  const visible = !!document.querySelector("#tools-placeholder .split-page")?.offsetParent;
  if (!visible) {
    clearInterval(toolStatusTimer);
    toolStatusTimer = null;
    return;
  }
  if (!toolStatusTimer) {
    serverFinder.started = false;
    refreshToolStopHotkey(); //the hotkeys may have been changed in Config
    toolStatusTimer = setInterval(refreshToolStatuses, 1000);
  }
  refreshToolStatuses();
}

async function loadTools() {
  syncToolSessionState();
  refreshToolStopHotkey();
  initializeAutoClickerTool();
  initializeBondTreatCalculator();
  initializeTicketPriceCalculator();
  initializeAutoGiftedBasicBeeTool();
  initializeSsaRollerTool();
  initializeHotbarBuffTool();
  initializeAlarms();
  initializeComparePatterns().catch((error) => console.error("Failed to load Compare Patterns:", error));

  switchToolsTab(
    document.getElementById(getActiveSubtab("activeToolsSubtab", "tools-autoclicker"))
  );
  syncToolStatusPollers();
  //last, so a failed settings read leaves the tools working
  loadInputs(await loadAllSettings());
  updateToolCards();
}

$("#tools-placeholder")
  .load("../htmlImports/tabs/tools.html", loadTools)
  .on("change input", updateToolCards)
  .on("click", ".tools-tab-item", (event) => {
    switchToolsTab(event.currentTarget);
    syncToolStatusPollers();
  })
  //patterns may have been imported or hidden since the page loaded
  .on("click", "#tools-compare-patterns", loadComparePatternChoices)
  .on("click", "#clear-pattern-results", (event) => {
    event.preventDefault();
    clearPatternResults();
  });
//runs after the sidebar's own switchTab handler, which tab.js registers first
$("#tabs-placeholder").on("click", ".sidebar-item", syncToolStatusPollers);
