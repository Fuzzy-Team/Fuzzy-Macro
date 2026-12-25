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

    const hotbarBuffPauseHotkey = document.getElementById("hotbar-buff-pause-hotkey");
    if (hotbarBuffPauseHotkey) {
      hotbarBuffPauseHotkey.textContent = settings.pause_keybind || "F2";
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
  if (delayInput) {
    if (!delayInput.value) delayInput.value = AUTO_GIFTED_BASIC_BEE_DEFAULT_DELAY;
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
  if (!window.eel || typeof eel.saveProfileSetting !== "function") return;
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

function renderHotbarBuffStatus(status) {
  if (!status) return;

  const state = document.getElementById("hotbar-buff-state");
  const lastSlot = document.getElementById("hotbar-buff-last-slot");
  const message = document.getElementById("hotbar-buff-message");
  const startButton = document.getElementById("hotbar-buff-start");
  const pauseButton = document.getElementById("hotbar-buff-pause");
  const stopButton = document.getElementById("hotbar-buff-stop");

  if (pauseButton) {
    pauseButton.textContent = status.state === "paused" ? "Resume" : "Pause";
    pauseButton.style.display = status.running || status.state === "paused" ? "" : "none";
  }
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

async function toggleHotbarBuffPause() {
  if (!window.eel || typeof eel.toggleHotbarBuffPause !== "function") return;

  try {
    await eel.toggleHotbarBuffPause()();
    await refreshHotbarBuffStatus();
  } catch (error) {
    console.error("Failed to pause hotbar buff tool:", error);
  }
}

function initializeHotbarBuffTool() {
  refreshHotbarBuffStatus();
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

// For text and attribute values. A profile can be imported, so none of it is trusted.
function escapeAlarmText(text) {
  return String(text).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function alarmRow(id) {
  return Array.from(document.querySelectorAll("#alarm-rows > [data-alarm-id]")).find((row) => row.dataset.alarmId === id);
}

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
        <div data-alarm-id="${escapeAlarmText(alarm.id)}" style="display:flex; flex-wrap:wrap; gap:0.5rem 0.75rem; align-items:center; padding-bottom:0.75rem; border-bottom:1px solid rgba(128,128,128,0.25);">
          <input class="textbox" data-field="name" type="text" maxlength="40" value="${escapeAlarmText(alarm.name ?? "Alarm")}" aria-label="Alarm name" style="width:11rem;" />
          <input class="textbox" data-field="duration" type="number" min="1" step="any" value="${alarm.duration / size}" aria-label="Alarm time" style="width:5rem;" />
          <select class="textbox bond-calc-select" data-field="unit" aria-label="Alarm time unit" style="width:5.5rem;">${unitOptions}</select>
          <select class="textbox bond-calc-select" data-field="alert" aria-label="Alert" style="width:5.5rem;">${alertOptions}</select>
          <label style="display:flex; align-items:center; gap:0.35rem;"><input type="checkbox" data-field="repeat"${alarm.repeat ? " checked" : ""} />Repeat</label>
          <label style="display:flex; align-items:center; gap:0.35rem;"><input type="checkbox" data-field="start_with_macro"${alarm.start_with_macro ? " checked" : ""} />Start with macro</label>
          ${buildInput(`alarm-keybind-${index}`, { name: "keybind", triggerFunction: "saveAlarmKeybind(this)", length: 8 })}
          <strong class="alarm-time" style="min-width:4.5rem;"></strong>
          <button type="button" class="purple-button alarm-toggle" data-action="toggle">Start</button>
          <button type="button" class="purple-button" data-action="reset">Reset</button>
          <button type="button" class="purple-button alarm-silence" data-action="silence" style="display:none;">Silence</button>
          <button type="button" class="purple-button" data-action="delete">Delete</button>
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
  if (!window.eel || typeof eel[name] !== "function") return;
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
  if (!window.eel || typeof eel.getAlarmStatus !== "function") return;
  // A read that failed is tried again here, once a second while the page is open.
  if (!alarmsLoaded) {
    if (!alarmRestoring) restoreAlarms();
    return;
  }
  try {
    for (const status of await eel.getAlarmStatus()()) {
      const row = alarmRow(status.id);
      if (!row) continue;
      row.querySelector(".alarm-time").textContent = status.alerting ? "ALARM!" : formatAlarmTime(status.remaining);
      row.querySelector(".alarm-toggle").textContent = status.running ? "Pause" : "Start";
      row.querySelector(".alarm-silence").style.display = status.alerting ? "" : "none";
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
      rows.textContent = "Could not load this profile's alarms. Trying again.";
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
    rows.textContent = "Could not show this profile's alarms. Trying again.";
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
  if (!window.eel || typeof eel.getServerHopState !== "function") return;
  const keep = document.getElementById("server_hop_keep_hopping").checked;
  document.getElementById("server-hop-keep-options").style.display = keep ? "" : "none";
  try {
    const order = serverListOrder();
    const state = serverListRequested
      ? await eel.getServerHopState(order)()
      : await eel.refreshServerList(order)();
    serverListRequested = true;
    if (order === serverListOrder()) renderServerHopState(state);
  } catch (error) {
    console.error("Failed to read Server Hop status:", error);
  }
}

async function refreshServerListTool(more = false) {
  renderServerHopState(await eel.refreshServerList(serverListOrder(), more)());
}

function onServerListOrderChange() {
  refreshServerListTool();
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

const FINDER_PAGE_SIZE = 25;
const serverFinder = { servers: [], version: null, started: false, starting: false, joining: false, open: "", shown: FINDER_PAGE_SIZE, busy: false, loading: false, error: "", message: "", filterKey: null };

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
  const actions = finderElement("div", "server-hop-actions");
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
    button(isBackup ? "Saved as backup" : "Add as backup", "purple-button", () => backUpFinderServer(server), isBackup);
  }
  const cannotJoin = server.hives === 0;
  button(cannotJoin ? "Server full" : "Join now", "purple-button", () => joinFinderServer(server),
    serverFinder.busy || serverFinder.joining || cannotJoin);
  button("Report on the website", "server-finder-link", () => eel.openFinderPage(server.id));
  panel.append(actions);
  if (serverFinder.message) {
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
      return element ? (element.type === "checkbox" ? element.checked : element.value) : "";
    }).concat(JSON.stringify(cachedSettings.server_finder_gear || {})).join("\u001f");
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

// hive colour, bees and level are the same settings as the filters on the page
const FINDER_PROFILE_FILTERS = { "profile-color": "server_finder_hive_color", "profile-bees": "server_finder_bees", "profile-level": "server_finder_level" };

async function openFinderProfile() {
  const settings = await loadAllSettings();
  const gear = settings.server_finder_gear || {};
  for (const name of finderGearInputs()) document.getElementById(`server-finder-${name}`).value = gear[name] ?? "";
  for (const [name, key] of Object.entries(FINDER_PROFILE_FILTERS)) {
    document.getElementById(`server-finder-${name}`).value = settings[key] || "";
  }
  document.getElementById("server-finder-profile").style.display = "flex";
}

function closeFinderProfile() {
  document.getElementById("server-finder-profile").style.display = "none";
}

async function saveFinderProfile() {
  const read = (name) => {
    const element = document.getElementById(`server-finder-${name}`);
    if (element.type !== "number" || element.value === "") return element.value;
    return String(Math.min(Number(element.max), Math.max(0, parseInt(element.value, 10) || 0)));
  };
  const gear = Object.fromEntries(finderGearInputs().map((name) => [name, read(name)]).filter(([, value]) => value !== ""));
  if (!(await saveSettingValue("general", "server_finder_gear", gear))) return;
  closeFinderProfile();
  for (const [name, key] of Object.entries(FINDER_PROFILE_FILTERS)) {
    const filter = document.getElementById(key);
    filter.value = filter.type === "number" ? read(name) || 0 : read(name);
    await saveServerFinderFilter(filter);
  }
  await loadAllSettings();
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
  await saveSettingValue("general", element.id, element.type === "number" ? Number(element.value) : element.value);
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
    serverFinder.message = "All three backup slots are full. Clear one in Config, under Rejoin.";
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
    const result = await eel.joinFinderServer(server.id)();
    serverFinder.message = result?.message || (result?.ok ? "" : "Could not open Roblox.");
  } catch (error) {
    serverFinder.message = String(error?.errorText || error);
  } finally {
    serverFinder.joining = false;
    renderServerFinder();
  }
}

function switchToolsTab(target) {
  switchSubtab("tools", target);
}

//each tool's status refreshes every second, but only while its panel is on screen
const TOOL_STATUS_POLLERS = [
  ["tools-autoclicker-tab", refreshAutoClickerStatus],
  ["tools-hotbar-buff-tab", refreshHotbarBuffStatus],
  ["tools-alarms-tab", refreshAlarmStatus],
  ["tools-auto-gifted-basic-bee-tab", refreshAutoGiftedBasicBeeStatus],
  ["tools-server-hop-tab", refreshServerHopStatus],
  ["tools-server-finder-tab", refreshServerFinderStatus],
  ["tools-ssa-roller-tab", refreshSsaRollerStatus],
  ["tools-mutation-rolling-tab", refreshMutationRollingStatus],
];
const toolStatusTimers = {};

//call after the main tab or tools subtab changes
function syncToolStatusPollers() {
  for (const [panelId, refresh] of TOOL_STATUS_POLLERS) {
    const visible = !!document.getElementById(panelId)?.offsetParent;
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
  initializeHotbarBuffTool();
  initializeAlarms();

  switchToolsTab(
    document.getElementById(getActiveSubtab("activeToolsSubtab", "tools-autoclicker"))
  );
  syncToolStatusPollers();
  //last, so a failed settings read leaves the tools working
  loadInputs(await loadAllSettings());
}

$("#tools-placeholder")
  .load("../htmlImports/tabs/tools.html", loadTools)
  .on("click", ".tools-tab-item", (event) => {
    switchToolsTab(event.currentTarget);
    syncToolStatusPollers();
  });
//runs after the sidebar's own switchTab handler, which tab.js registers first
$("#tabs-placeholder").on("click", ".sidebar-item", syncToolStatusPollers);
