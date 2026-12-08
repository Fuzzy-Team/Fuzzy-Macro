let autoClickerTimer = null;
let toolSessionSynced = false;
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

function updateBondTreatCalculator() {
  const el = getBondCalcElements();
  if (!el.start || !el.end || !el.bonus || !el.beeCount || !el.breakdown) return;

  const startLevel = parseInt(el.start.value, 10);
  const endLevel = parseInt(el.end.value, 10);
  let bonusPercent = parseFloat(el.bonus.value);
  let beeCount = parseInt(el.beeCount.value, 10);

  if (Number.isNaN(bonusPercent) || bonusPercent < 0) bonusPercent = 0;
  if (bonusPercent > 300) bonusPercent = 300;
  el.bonus.value = bonusPercent;

  if (Number.isNaN(beeCount) || beeCount < 1) beeCount = 1;
  if (beeCount > 50) beeCount = 50;
  el.beeCount.value = beeCount;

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

  if (!el.start.value) el.start.value = "1";
  if (!el.end.value) el.end.value = "20";
  if (!el.bonus.value) el.bonus.value = "20";
  if (!el.beeCount.value) el.beeCount.value = "50";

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

function calculateTicketPurchase(nextPrice, ticketCount) {
  const ticketsToBuy = Math.max(0, Math.min(TICKET_CALC_MAX_TICKETS, Math.floor(Number(ticketCount) || 0)));
  const ticketsAlreadyBought = getTicketsBoughtFromNextPrice(nextPrice);
  let totalCost = 0;
  let finalTicketPrice = 0;

  for (let index = 0; index < ticketsToBuy; index += 1) {
    const ticketPrice = index === 0 ? nextPrice : getTicketPriceAfterBought(ticketsAlreadyBought + index);
    totalCost += ticketPrice;
    finalTicketPrice = ticketPrice;
  }

  return {
    ticketsAlreadyBought,
    ticketsToBuy,
    totalCost,
    averagePrice: ticketsToBuy > 0 ? totalCost / ticketsToBuy : 0,
    finalTicketPrice,
    nextPriceAfterPurchase: getTicketPriceAfterBought(ticketsAlreadyBought + ticketsToBuy),
  };
}

function calculateTicketsForBudget(nextPrice, budget) {
  const ticketsAlreadyBought = getTicketsBoughtFromNextPrice(nextPrice);
  const honeyBudget = Math.max(0, Number(budget) || 0);
  let totalCost = 0;
  let tickets = 0;

  while (tickets < TICKET_CALC_MAX_TICKETS) {
    const ticketPrice = tickets === 0 ? nextPrice : getTicketPriceAfterBought(ticketsAlreadyBought + tickets);
    if (totalCost + ticketPrice > honeyBudget) break;
    totalCost += ticketPrice;
    tickets += 1;
  }

  return { tickets, totalCost };
}

function updateTicketPriceCalculator() {
  const el = getTicketCalcElements();
  if (!el.nextPrice || !el.nextPriceUnit || !el.customAmount || !el.budget || !el.budgetUnit || !el.presetBreakdown) return;

  const rawNextPrice = Number(el.nextPrice.value);
  const nextPrice = normalizeTicketPrice(el.nextPrice.value, el.nextPriceUnit.value);
  const budget = Math.max(0, (Number(el.budget.value) || 0) * (Number(el.budgetUnit.value) || 1));
  let customAmount = Math.floor(Number(el.customAmount.value) || 1);

  if (customAmount < 1) customAmount = 1;
  if (customAmount > TICKET_CALC_MAX_TICKETS) customAmount = TICKET_CALC_MAX_TICKETS;
  el.customAmount.value = customAmount;

  if (el.warning) {
    const rawWholePrice = rawNextPrice * (Number(el.nextPriceUnit.value) || 1);
    const isRounded = Number.isFinite(rawWholePrice) && rawWholePrice > 0 && rawWholePrice !== nextPrice;
    el.warning.style.display = isRounded ? "block" : "none";
    el.warning.textContent = "Ticket prices below 100K are raised to 100K, and prices are rounded to the nearest 1,000 honey.";
  }

  const budgetPurchase = calculateTicketsForBudget(nextPrice, budget);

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

  if (!el.nextPrice.value) el.nextPrice.value = "100";
  if (!el.nextPriceUnit.value) el.nextPriceUnit.value = "1000000";
  if (!el.customAmount.value) el.customAmount.value = "1";
  if (!el.budget.value) el.budget.value = "0";
  if (!el.budgetUnit.value) el.budgetUnit.value = "1000000";

  [el.nextPrice, el.nextPriceUnit, el.customAmount, el.budget, el.budgetUnit].forEach((input) => {
    input.addEventListener("change", updateTicketPriceCalculator);
    input.addEventListener("input", updateTicketPriceCalculator);
  });

  updateTicketPriceCalculator();
}

function getAutoClickerInterval() {
  const input = document.getElementById("autoclicker_interval_ms");
  if (!input) return AUTOCLICKER_DEFAULT_INTERVAL;

  let interval = parseInt(input.value, 10);
  if (Number.isNaN(interval)) interval = AUTOCLICKER_DEFAULT_INTERVAL;
  if (interval < AUTOCLICKER_MIN_INTERVAL) interval = AUTOCLICKER_MIN_INTERVAL;

  input.value = interval;
  return interval;
}

function getAutoClickerStartDelay() {
  const input = document.getElementById("autoclicker_start_delay_seconds");
  if (!input) return AUTOCLICKER_DEFAULT_START_DELAY;

  let delay = parseInt(input.value, 10);
  if (Number.isNaN(delay)) delay = AUTOCLICKER_DEFAULT_START_DELAY;
  delay = Math.min(10, Math.max(0, delay));

  input.value = delay;
  return delay;
}

async function refreshToolStopHotkey() {
  if (typeof loadAllSettings !== "function") return;

  try {
    const settings = await loadAllSettings();
    const stopKey = settings.stop_keybind || "F3";
    const autoClickerStartKey = settings.autoclicker_keybind || "Not set";
    const autoGiftedBasicBeeStartKey = settings.auto_gifted_basic_bee_start_keybind || "Not set";

    const autoClickerStartHotkey = document.getElementById("autoclicker_start_hotkey");
    if (autoClickerStartHotkey) {
      autoClickerStartHotkey.textContent = autoClickerStartKey;
    }

    const autoClickerStopHotkey = document.getElementById("autoclicker_stop_hotkey");
    if (autoClickerStopHotkey) {
      autoClickerStopHotkey.textContent = stopKey;
    }

    const autoGiftedBasicBeeStopHotkey = document.getElementById("auto-gifted-basic-bee-stop-hotkey");
    if (autoGiftedBasicBeeStopHotkey) {
      autoGiftedBasicBeeStopHotkey.textContent = stopKey;
    }

    const ssaRollerStopHotkey = document.getElementById("ssa-roller-stop-hotkey");
    if (ssaRollerStopHotkey) {
      ssaRollerStopHotkey.textContent = stopKey;
    }

    const serverHopStopHotkey = document.getElementById("server-hop-stop-hotkey");
    if (serverHopStopHotkey) {
      serverHopStopHotkey.textContent = stopKey;
    }

    const mutationRollingStopHotkey = document.getElementById("mutation-rolling-stop-hotkey");
    if (mutationRollingStopHotkey) {
      mutationRollingStopHotkey.textContent = stopKey;
    }

    const mutationRollingStartHotkey = document.getElementById("mutation-rolling-start-hotkey");
    if (mutationRollingStartHotkey) {
      mutationRollingStartHotkey.textContent = settings.mutation_rolling_start_keybind || "Not set";
    }

    const autoGiftedBasicBeeStartHotkey = document.getElementById("auto-gifted-basic-bee-start-hotkey");
    if (autoGiftedBasicBeeStartHotkey) {
      autoGiftedBasicBeeStartHotkey.textContent = autoGiftedBasicBeeStartKey;
    }

    const hotbarBuffStartHotkey = document.getElementById("hotbar-buff-start-hotkey");
    if (hotbarBuffStartHotkey) {
      hotbarBuffStartHotkey.textContent = settings.hotbar_buff_start_keybind || "F4";
    }

    const hotbarBuffStopHotkey = document.getElementById("hotbar-buff-stop-hotkey");
    if (hotbarBuffStopHotkey) {
      hotbarBuffStopHotkey.textContent = stopKey;
    }
  } catch (error) {
    console.error("Failed to load tool stop hotkey:", error);
  }
}

function onAutoClickerIntervalChange() {
  getAutoClickerInterval();
}

function onAutoClickerStartDelayChange() {
  getAutoClickerStartDelay();
}

function renderAutoClickerStatus(status) {
  if (!status) return;

  autoClickerTimer = status.running ? true : null;

  const startButton = document.getElementById("autoclicker_start");
  if (startButton) {
    startButton.classList.toggle("active", !!status.running);
    startButton.innerText = status.running ? "Running" : "Start";
    startButton.style.display = status.running ? "none" : "";
  }

  const stopButton = document.getElementById("autoclicker_stop");
  if (stopButton) {
    stopButton.classList.toggle("active", !!status.running);
    stopButton.style.display = status.running ? "" : "none";
  }

  const statusElement = document.getElementById("autoclicker_status");
  if (statusElement) {
    statusElement.textContent = status.message || "Ready";
  }
}

async function refreshAutoClickerStatus() {
  if (!window.eel || typeof eel.getAutoClickerStatus !== "function") return;

  try {
    const status = await eel.getAutoClickerStatus()();
    renderAutoClickerStatus(status);
  } catch (error) {
    console.error("Failed to refresh auto clicker status:", error);
  }
}

async function syncToolSessionState() {
  if (toolSessionSynced) return;
  if (!window.eel || typeof eel.syncToolSession !== "function") return;

  try {
    const result = await eel.syncToolSession(TOOL_SESSION_ID)();
    toolSessionSynced = true;

    if (result?.status?.auto_clicker) {
      renderAutoClickerStatus(result.status.auto_clicker);
    }

    if (result?.status?.auto_gifted_basic_bee) {
      renderAutoGiftedBasicBeeStatus(result.status.auto_gifted_basic_bee);
    }

    if (result?.status?.ssa_roller) {
      renderSsaRollerStatus(result.status.ssa_roller);
    }

    if (result?.status?.server_hop) {
      renderServerHopStatus(result.status.server_hop);
    }

    if (result?.status?.mutation_rolling) {
      renderMutationRollingStatus(result.status.mutation_rolling);
    }

    if (result?.status?.hotbar_buff) {
      renderHotbarBuffStatus(result.status.hotbar_buff);
    }
  } catch (error) {
    console.error("Failed to sync tool session:", error);
  }
}

async function startAutoClicker() {
  if (!window.eel || typeof eel.startAutoClickerTool !== "function") return;
  if (autoClickerTimer) return;

  const startButton = document.getElementById("autoclicker_start");
  if (startButton) {
    startButton.classList.add("active");
    startButton.innerText = "Starting...";
  }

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
  if (!window.eel || typeof eel.stopAutoClickerTool !== "function") return;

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
  const intervalInput = document.getElementById("autoclicker_interval_ms");
  if (intervalInput && !intervalInput.value) {
    intervalInput.value = AUTOCLICKER_DEFAULT_INTERVAL;
  }
  const startDelayInput = document.getElementById("autoclicker_start_delay_seconds");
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
  const startButton = document.getElementById("auto-gifted-basic-bee-start");
  const stopButton = document.getElementById("auto-gifted-basic-bee-stop");

  if (state) state.textContent = status.state || "idle";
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
  if (lastText) lastText.textContent = status.last_detected_text || "None";

  if (startButton) {
    startButton.classList.toggle("active", !!status.running);
    startButton.textContent = "Start";
    startButton.style.display = status.running ? "none" : "";
  }

  if (stopButton) {
    stopButton.classList.toggle("active", !!status.running);
    stopButton.style.display = status.running ? "" : "none";
  }
}

async function refreshAutoGiftedBasicBeeStatus() {
  if (!window.eel || typeof eel.getAutoGiftedBasicBeeStatus !== "function") return;
  try {
    const status = await eel.getAutoGiftedBasicBeeStatus()();
    renderAutoGiftedBasicBeeStatus(status);
  } catch (error) {
    console.error("Failed to refresh Auto Gifted Basic Bee status:", error);
  }
}

async function startAutoGiftedBasicBeeTool() {
  if (!window.eel || typeof eel.startAutoGiftedBasicBeeTool !== "function") return;
  const delay = getAutoGiftedBasicBeeDelay();
  const pauseSettings = getAutoGiftedBasicBeePauseSettings();

  try {
    const result = await eel.startAutoGiftedBasicBeeTool(delay, pauseSettings)();
    const message = document.getElementById("auto-gifted-basic-bee-message");
    if (message && result && result.message) {
      message.textContent = result.message;
    }
    await refreshAutoGiftedBasicBeeStatus();
  } catch (error) {
    console.error("Failed to start Auto Gifted Basic Bee tool:", error);
  }
}

async function stopAutoGiftedBasicBeeTool() {
  if (!window.eel || typeof eel.stopAutoGiftedBasicBeeTool !== "function") return;

  try {
    const result = await eel.stopAutoGiftedBasicBeeTool()();
    const message = document.getElementById("auto-gifted-basic-bee-message");
    if (message && result && result.message) {
      message.textContent = result.message;
    }
    await refreshAutoGiftedBasicBeeStatus();
  } catch (error) {
    console.error("Failed to stop Auto Gifted Basic Bee tool:", error);
  }
}

function initializeAutoGiftedBasicBeeTool() {
  const delayInput = document.getElementById("auto-gifted-basic-bee-delay");
  if (delayInput && !delayInput.value) {
    delayInput.value = AUTO_GIFTED_BASIC_BEE_DEFAULT_DELAY;
  }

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
  if (!window.eel || typeof eel.saveProfileSetting !== "function") return;
  eel.saveProfileSetting("ssa_roller_settings", getSsaRollerConfig())().catch((error) => {
    console.error("Failed to save SSA Roller settings:", error);
  });
}

async function restoreSsaRollerSettings() {
  const mainSelect = document.getElementById("ssa-main-passive");
  if (!mainSelect || !mainSelect.options.length) return;

  let saved = {};
  try {
    saved = (await loadAllSettings()).ssa_roller_settings || {};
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
  set("ssa-roller-state", status.state || "idle");
  set("ssa-roller-rolls", status.rolls ?? 0);
  set("ssa-roller-honey", `${status.honey_spent_b ?? 0}b`);
  set("ssa-roller-message", status.message || "Ready");
  set("ssa-roller-last-text", status.last_detected_text || "None");

  const startButton = document.getElementById("ssa-roller-start");
  const stopButton = document.getElementById("ssa-roller-stop");
  if (startButton) startButton.style.display = status.running ? "none" : "";
  if (stopButton) stopButton.style.display = status.running ? "" : "none";
}

async function refreshSsaRollerStatus() {
  if (!window.eel || typeof eel.getSsaRollerStatus !== "function") return;
  try {
    renderSsaRollerStatus(await eel.getSsaRollerStatus()());
  } catch (error) {
    console.error("Failed to refresh SSA Roller status:", error);
  }
}

async function startSsaRollerTool() {
  if (!window.eel || typeof eel.startSsaRollerTool !== "function") return;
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
  if (!window.eel || typeof eel.stopSsaRollerTool !== "function") return;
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
        `<label style="display:flex; align-items:center; gap:0.5rem;"><input type="checkbox" value="${key}" disabled />${label}</label>`
    )
    .join("");

  const statOptions =
    `<option value="">None</option>` +
    Object.entries(SSA_STATS).map(([key, [label]]) => `<option value="${key}">${label}</option>`).join("");
  const rows = [];
  for (let i = 0; i < SSA_STAT_ROWS; i += 1) {
    rows.push(`
      <div style="display:flex; gap:0.5rem; align-items:center;">
        <select class="textbox bond-calc-select" style="flex:1;">${statOptions}</select>
        <input class="textbox" type="number" min="0" step="1" placeholder="Min %" style="width:6rem;" />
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

// name: [can be flat, can be percent]
const MUTATION_ROLLING_TYPES = {
  "Ability Rate": [false, true],
  "Gather Amount": [true, true],
  "Convert Amount": [true, true],
  "Instant Conversion": [false, true],
  "Critical Chance": [false, true],
  Attack: [true, true],
  Energy: [false, true],
  Movespeed: [true, false],
};
const MUTATION_ROLLING_DEFAULT_ROLLS = 100;

function getMutationRollingConfig() {
  return {
    mutations: Array.from(document.querySelectorAll("#mutation-rolling-rows > div"))
      .filter((row) => row.querySelector("input[type=checkbox]").checked)
      .map((row) => ({
        name: row.dataset.name,
        min: parseFloat(row.querySelector("input[type=number]").value) || 0,
        percent: row.querySelector("select").value === "percent",
      })),
    rolls: mutationRollingInteger("mutation-rolling-rolls"),
    neon: document.getElementById("mutation-rolling-neon").checked,
    neon_limit: mutationRollingInteger("mutation-rolling-neon-limit"),
  };
}

// Number, not parseInt, so "1e3" is 1000 and not 1. Anything that isn't a whole number is 0, which the backend rejects.
function mutationRollingInteger(id) {
  const value = Number(document.getElementById(id).value);
  return Number.isInteger(value) ? value : 0;
}

// The tool page runs in an incognito browser, so the form is saved in the profile settings.
// A hotkey start has no form and uses the saved copy.
function saveMutationRollingSettings() {
  if (!window.eel || typeof eel.saveProfileSetting !== "function") return;
  eel.saveProfileSetting("mutation_rolling_settings", getMutationRollingConfig())().catch((error) => {
    console.error("Failed to save Mutation Rolling settings:", error);
  });
}

let mutationRollingEdited = false;

async function restoreMutationRollingSettings() {
  if (!document.querySelector("#mutation-rolling-rows > div")) return;

  mutationRollingEdited = false;
  let saved = {};
  try {
    saved = (await loadAllSettings()).mutation_rolling_settings || {};
  } catch (error) {
    // Keep the current form; clearing it would turn a temporary failure into data loss.
    console.error("Failed to load Mutation Rolling settings:", error);
    return;
  }
  // An edit made while the settings were loading is newer than what was loaded.
  if (mutationRollingEdited) return;

  // Reset first: the next profile may have no saved config, and stale values would be saved into it.
  document.querySelectorAll("#mutation-rolling-rows > div").forEach((row) => {
    const rule = (saved.mutations || []).find((entry) => entry.name === row.dataset.name);
    const [flat, percent] = MUTATION_ROLLING_TYPES[row.dataset.name];
    row.querySelector("input[type=checkbox]").checked = !!rule;
    row.querySelector("input[type=number]").value = rule && rule.min > 0 ? rule.min : "";
    row.querySelector("select").value = (rule && !rule.percent && flat) || !percent ? "flat" : "percent";
  });
  document.getElementById("mutation-rolling-rolls").value = saved.rolls || MUTATION_ROLLING_DEFAULT_ROLLS;
  document.getElementById("mutation-rolling-neon").checked = !!saved.neon;
  document.getElementById("mutation-rolling-neon-limit").value = saved.neon_limit || 1;
}

function renderMutationRollingStatus(status) {
  if (!status) return;
  const set = (id, text) => {
    const element = document.getElementById(id);
    if (element) element.textContent = text;
  };
  set("mutation-rolling-state", status.state || "idle");
  set(
    "mutation-rolling-slot",
    status.bee_slot_x != null && status.bee_slot_y != null ? `${status.bee_slot_x}, ${status.bee_slot_y}` : "Not captured"
  );
  set("mutation-rolling-count", status.rolls ?? 0);
  set("mutation-rolling-neonberries", status.neonberries ?? 0);
  set("mutation-rolling-mutation", status.mutation || "None");
  set("mutation-rolling-message", status.message || "Ready");
  set("mutation-rolling-last-text", status.last_detected_text || "None");

  const startButton = document.getElementById("mutation-rolling-start");
  const stopButton = document.getElementById("mutation-rolling-stop");
  if (startButton) startButton.style.display = status.running ? "none" : "";
  if (stopButton) stopButton.style.display = status.running ? "" : "none";
}

async function refreshMutationRollingStatus() {
  if (!window.eel || typeof eel.getMutationRollingStatus !== "function") return;
  try {
    renderMutationRollingStatus(await eel.getMutationRollingStatus()());
  } catch (error) {
    console.error("Failed to refresh Mutation Rolling status:", error);
  }
}

async function startMutationRollingTool() {
  if (!window.eel || typeof eel.startMutationRollingTool !== "function") return;
  try {
    const result = await eel.startMutationRollingTool(getMutationRollingConfig())();
    const message = document.getElementById("mutation-rolling-message");
    if (message && result && result.message) message.textContent = result.message;
    if (result?.ok) await refreshMutationRollingStatus();
  } catch (error) {
    console.error("Failed to start Mutation Rolling tool:", error);
  }
}

async function stopMutationRollingTool() {
  if (!window.eel || typeof eel.stopMutationRollingTool !== "function") return;
  try {
    await eel.stopMutationRollingTool()();
    await refreshMutationRollingStatus();
  } catch (error) {
    console.error("Failed to stop Mutation Rolling tool:", error);
  }
}

function initializeMutationRollingTool() {
  const rows = document.getElementById("mutation-rolling-rows");
  if (!rows || rows.children.length) return;

  // Each mutation only offers the forms it can have, so an impossible minimum can't be entered.
  rows.innerHTML = Object.entries(MUTATION_ROLLING_TYPES)
    .map(([name, [flat, percent]]) => {
      const options = (flat ? `<option value="flat">Flat</option>` : "") + (percent ? `<option value="percent">%</option>` : "");
      return `
        <div data-name="${name}" style="display:flex; gap:0.5rem; align-items:center;">
          <label style="flex:1; display:flex; align-items:center; gap:0.5rem;"><input type="checkbox" />${name}</label>
          <input class="textbox" type="number" min="0" step="any" placeholder="Min" aria-label="${name} minimum" style="width:6rem;" />
          <select class="textbox bond-calc-select" aria-label="${name} unit" style="width:5.5rem;">${options}</select>
        </div>`;
    })
    .join("");

  restoreMutationRollingSettings();
  document.getElementById("tools-mutation-rolling-tab").addEventListener("change", () => {
    mutationRollingEdited = true;
    saveMutationRollingSettings();
  });

  refreshMutationRollingStatus();
}

const SERVER_HOP_DEFAULTS = { target: "low", auto: false, max_hops: 0, stop_at_night: true };
const SERVER_HOP_MACRO_RUNNING_MESSAGE = "Stop the macro before starting this tool.";
//keep the macro-running refusal on screen while the one-second status poll refreshes state and buttons
let serverHopRefusalHeld = false;
//last real status received, so a tab switch can drop the refusal without waiting for the next read
let serverHopLastStatus = null;
//cursors of the pages before the one on screen, so Previous never depends on the API's own back cursor
//pages already fetched stay in pages, since Roblox allows only a few list requests a minute; only Refresh asks again
const serverHopList = { cursors: [], cursor: null, next: null, loaded: false, busy: false, pages: new Map() };

function getServerHopConfig() {
  return {
    target: document.getElementById("server-hop-target").value,
    auto: document.getElementById("server-hop-auto").checked,
    max_hops: Math.max(0, Math.min(1000, parseInt(document.getElementById("server-hop-max-hops").value, 10) || 0)),
    stop_at_night: document.getElementById("server-hop-stop-at-night").checked,
  };
}

function saveServerHopSettings() {
  if (!window.eel) return;
  eel.saveProfileSetting("server_hop_settings", getServerHopConfig())().catch((error) => {
    console.error("Failed to save Server Hop settings:", error);
  });
}

async function restoreServerHopSettings() {
  //the Tools tab HTML may not have loaded yet (profile switch right after launch)
  if (!document.getElementById("server-hop-target")) return;
  let saved = {};
  try {
    saved = (await loadAllSettings()).server_hop_settings || {};
  } catch (error) {
    console.error("Failed to load Server Hop settings:", error);
  }
  const config = { ...SERVER_HOP_DEFAULTS, ...saved };
  document.getElementById("server-hop-target").value = config.target === "high" ? "high" : "low";
  document.getElementById("server-hop-auto").checked = !!config.auto;
  document.getElementById("server-hop-max-hops").value = config.max_hops;
  document.getElementById("server-hop-stop-at-night").checked = config.stop_at_night !== false;
  updateServerHopControls();
}

function updateServerHopControls() {
  const auto = document.getElementById("server-hop-auto").checked;
  document.getElementById("server-hop-start").textContent = auto ? "Start Hopping" : "Hop";
  document.getElementById("server-hop-max-hops").disabled = !auto;
  document.getElementById("server-hop-stop-at-night").disabled = !auto;
}

function renderServerHopStatus(status, preserveMessage = false) {
  if (!status) return;
  serverHopLastStatus = status;
  const set = (id, text) => {
    const element = document.getElementById(id);
    if (element) element.textContent = text;
  };
  set("server-hop-state", status.state || "idle");
  set("server-hop-hops", status.hops ?? 0);
  set("server-hop-tried", status.tried ?? 0);
  if (!preserveMessage) set("server-hop-message", status.message || "Ready");

  const startButton = document.getElementById("server-hop-start");
  const stopButton = document.getElementById("server-hop-stop");
  if (startButton) startButton.style.display = status.running ? "none" : "";
  if (stopButton) stopButton.style.display = status.running ? "" : "none";
}

async function refreshServerHopStatus() {
  if (!window.eel || typeof eel.getServerHopStatus !== "function") return;
  try {
    const status = await eel.getServerHopStatus()();
    if (serverHopRefusalHeld && typeof eel.getRunState === "function") {
      try {
        if ((await eel.getRunState()()) === 3) serverHopRefusalHeld = false;
      } catch (error) {
        //keep the refusal if the macro state cannot be read
      }
    }
    renderServerHopStatus(status, serverHopRefusalHeld);
  } catch (error) {
    console.error("Failed to refresh Server Hop status:", error);
  }
}

//a tab switch ends the refusal and restores the last real status at once;
//the refresh below then replaces it with the current status
function clearServerHopRefusal() {
  serverHopRefusalHeld = false;
  if (serverHopLastStatus) renderServerHopStatus(serverHopLastStatus);
}

async function startServerHopTool() {
  if (!window.eel || typeof eel.startServerHopTool !== "function") return;
  //a new attempt replaces any refusal from the previous attempt
  serverHopRefusalHeld = false;
  try {
    const result = await eel.startServerHopTool(getServerHopConfig())();
    serverHopRefusalHeld = !!result && result.ok === false && result.message === SERVER_HOP_MACRO_RUNNING_MESSAGE;
    const message = document.getElementById("server-hop-message");
    if (message && result && result.message) message.textContent = result.message;
    await refreshServerHopStatus();
  } catch (error) {
    console.error("Failed to start Server Hop tool:", error);
  }
}

async function stopServerHopTool() {
  if (!window.eel || typeof eel.stopServerHopTool !== "function") return;
  try {
    await eel.stopServerHopTool()();
    await refreshServerHopStatus();
  } catch (error) {
    console.error("Failed to stop Server Hop tool:", error);
  }
}

function renderServerHopList(page) {
  const body = document.getElementById("server-hop-list");
  body.replaceChildren();
  for (const server of page.servers) {
    const row = body.insertRow();
    row.insertCell().textContent = server.id.slice(0, 8);
    row.insertCell().textContent = `${server.playing ?? "?"}/${server.max_players ?? "?"}`;
    row.insertCell().textContent = server.ping == null ? "?" : `${Math.round(server.ping)} ms`;
    row.insertCell().textContent = server.full ? "Full" : "Joinable";
  }
  const pageNumber = serverHopList.cursors.length + 1;
  document.getElementById("server-hop-list-info").textContent = page.servers.length
    ? `Page ${pageNumber}, ${page.servers.length} servers, loaded ${new Date(page.fetched_at * 1000).toLocaleTimeString()}`
    : "No servers with room right now";
}

//cursor is the page to load; the stack of earlier pages is changed by the caller only after the page arrives
async function loadServerHopPage(cursor, cursors, force = false) {
  if (!window.eel || typeof eel.getServerHopPage !== "function" || serverHopList.busy) return;
  serverHopList.busy = true;
  const info = document.getElementById("server-hop-list-info");
  const targetSelect = document.getElementById("server-hop-target");
  const buttons = ["server-hop-refresh", "server-hop-prev", "server-hop-next"].map((id) => document.getElementById(id));
  buttons.forEach((button) => (button.disabled = true));
  targetSelect.disabled = true;
  info.textContent = "Loading...";
  try {
    let page = force ? null : serverHopList.pages.get(cursor);
    if (!page) {
      page = await eel.getServerHopPage(targetSelect.value, cursor)();
      if (!page.ok) {
        info.textContent = page.message;
        return;
      }
      serverHopList.pages.set(cursor, page);
    }
    serverHopList.cursors = cursors;
    serverHopList.cursor = cursor;
    serverHopList.next = page.next || null;
    serverHopList.loaded = true;
    renderServerHopList(page);
  } catch (error) {
    console.error("Failed to load the server list:", error);
    info.textContent = "Could not load the server list.";
  } finally {
    serverHopList.busy = false;
    targetSelect.disabled = false;
    document.getElementById("server-hop-refresh").disabled = false;
    document.getElementById("server-hop-prev").disabled = !serverHopList.cursors.length;
    document.getElementById("server-hop-next").disabled = !serverHopList.next;
  }
}

//Refresh reloads the page on screen, or the first page when nothing has loaded yet
function refreshServerHopList() {
  return loadServerHopPage(serverHopList.cursor, serverHopList.cursors, true);
}

function serverHopListPage(direction) {
  if (direction > 0) {
    return loadServerHopPage(serverHopList.next, [...serverHopList.cursors, serverHopList.cursor]);
  }
  const cursors = serverHopList.cursors.slice(0, -1);
  return loadServerHopPage(serverHopList.cursors[serverHopList.cursors.length - 1], cursors);
}

function resetServerHopList() {
  Object.assign(serverHopList, { cursors: [], cursor: null, next: null, loaded: false });
  serverHopList.pages.clear();
  document.getElementById("server-hop-list").replaceChildren();
  return refreshServerHopList();
}

async function initializeServerHopTool() {
  const panel = document.getElementById("tools-server-hop-tab");
  if (!panel || panel.dataset.ready) return;
  panel.dataset.ready = "1";
  await restoreServerHopSettings();
  panel.addEventListener("change", (event) => {
    serverHopRefusalHeld = false;
    updateServerHopControls();
    saveServerHopSettings();
    //the list is ordered by the chosen target, so a new target starts at page one
    if (event.target.id === "server-hop-target") resetServerHopList();
    refreshServerHopStatus();
  });
  //the first look at the list waits for the tab, since Roblox limits how often it can be fetched
  document.getElementById("tools-server-hop")?.addEventListener("click", () => {
    if (!serverHopList.loaded) refreshServerHopList();
  });
  refreshServerHopStatus();
}

function renderHotbarBuffStatus(status) {
  if (!status) return;

  const state = document.getElementById("hotbar-buff-state");
  const lastSlot = document.getElementById("hotbar-buff-last-slot");
  const message = document.getElementById("hotbar-buff-message");
  const startButton = document.getElementById("hotbar-buff-start");
  const stopButton = document.getElementById("hotbar-buff-stop");

  if (state) state.textContent = status.state || "idle";
  if (lastSlot) lastSlot.textContent = status.last_slot ? `Slot ${status.last_slot}` : "None";
  if (message) message.textContent = status.message || "Ready";

  if (startButton) {
    startButton.classList.toggle("active", !!status.running);
    startButton.textContent = "Start";
    startButton.style.display = status.running ? "none" : "";
  }

  if (stopButton) {
    stopButton.classList.toggle("active", !!status.running);
    stopButton.style.display = status.running ? "" : "none";
  }
}

async function refreshHotbarBuffStatus() {
  if (!window.eel || typeof eel.getHotbarBuffStatus !== "function") return;

  try {
    const status = await eel.getHotbarBuffStatus()();
    renderHotbarBuffStatus(status);
  } catch (error) {
    console.error("Failed to refresh hotbar buff status:", error);
  }
}

async function startHotbarBuffTool() {
  if (!window.eel || typeof eel.startHotbarBuffTool !== "function") return;

  try {
    const result = await eel.startHotbarBuffTool()();
    const message = document.getElementById("hotbar-buff-message");
    if (message && result && result.message) {
      message.textContent = result.message;
    }
    await refreshHotbarBuffStatus();
  } catch (error) {
    console.error("Failed to start hotbar buff tool:", error);
  }
}

async function stopHotbarBuffTool() {
  if (!window.eel || typeof eel.stopHotbarBuffTool !== "function") return;

  try {
    const result = await eel.stopHotbarBuffTool()();
    const message = document.getElementById("hotbar-buff-message");
    if (message && result && result.message) {
      message.textContent = result.message;
    }
    await refreshHotbarBuffStatus();
  } catch (error) {
    console.error("Failed to stop hotbar buff tool:", error);
  }
}

function initializeHotbarBuffTool() {
  refreshHotbarBuffStatus();
  switchHotbarBuffToolSlot(1);
}

function switchHotbarBuffToolSlot(slot) {
  Array.from(document.getElementsByClassName("hotbar-buff-tool-slot")).forEach((button) => {
    button.classList.remove("active");
  });
  Array.from(document.getElementsByClassName("hotbar-buff-tool-panel")).forEach((panel) => {
    panel.classList.remove("active");
  });

  const button = document.getElementById(`hotbar-buff-tool-slot-${slot}`);
  const panel = document.getElementById(`hotbar-buff-tool-slot-${slot}-panel`);
  if (!button || !panel) return;

  button.classList.add("active");
  panel.classList.add("active");
}

function switchToolsTab(target) {
  switchSubtab("tools", target);
}

//each tool's status refreshes every second, but only while its panel is on screen
const TOOL_STATUS_POLLERS = [
  ["tools-autoclicker-tab", refreshAutoClickerStatus],
  ["tools-hotbar-buff-tab", refreshHotbarBuffStatus],
  ["tools-auto-gifted-basic-bee-tab", refreshAutoGiftedBasicBeeStatus],
  ["tools-ssa-roller-tab", refreshSsaRollerStatus],
  ["tools-mutation-rolling-tab", refreshMutationRollingStatus],
  ["tools-server-hop-tab", refreshServerHopStatus],
];
const toolStatusTimers = {};

//call after the main tab or tools subtab changes
function syncToolStatusPollers() {
  for (const [panelId, refresh] of TOOL_STATUS_POLLERS) {
    const visible = !!document.getElementById(panelId)?.offsetParent;
    if (!visible && panelId === "tools-server-hop-tab") serverHopRefusalHeld = false;
    if (visible && !toolStatusTimers[panelId]) {
      refresh();
      toolStatusTimers[panelId] = setInterval(refresh, 1000);
    } else if (!visible && toolStatusTimers[panelId]) {
      clearInterval(toolStatusTimers[panelId]);
      delete toolStatusTimers[panelId];
    }
  }
}

async function loadTools() {
  syncToolSessionState();
  refreshToolStopHotkey();
  initializeAutoClickerTool();
  initializeBondTreatCalculator();
  initializeTicketPriceCalculator();
  initializeAutoGiftedBasicBeeTool();
  initializeSsaRollerTool();
  initializeMutationRollingTool();
  await initializeServerHopTool();
  initializeHotbarBuffTool();

  switchToolsTab(
    document.getElementById(getActiveSubtab("activeToolsSubtab", "tools-autoclicker"))
  );
  //the saved subtab can be Server Hop, whose first page otherwise waits for a nav click
  const hopNav = document.getElementById("tools-server-hop");
  if (hopNav && hopNav.classList.contains("active") && !serverHopList.loaded) {
    refreshServerHopList();
  }
  syncToolStatusPollers();
  //last, so a failed settings read leaves the tools working
  loadInputs(await loadAllSettings());
}

$("#tools-placeholder")
  .load("../htmlImports/tabs/tools.html", loadTools)
  .on("click", ".tools-tab-item", (event) => {
    switchToolsTab(event.currentTarget);
    clearServerHopRefusal();
    syncToolStatusPollers();
    if (event.currentTarget.id === "tools-server-hop") refreshServerHopStatus();
  });
//runs after the sidebar's own switchTab handler, which tab.js registers first
$("#tabs-placeholder").on("click", ".sidebar-item", () => {
  clearServerHopRefusal();
  syncToolStatusPollers();
  //the tab is shown by switchTab; refresh after it has run even if this handler ran first
  setTimeout(() => {
    if (document.getElementById("tools-server-hop-tab")?.offsetParent) refreshServerHopStatus();
  }, 0);
});
