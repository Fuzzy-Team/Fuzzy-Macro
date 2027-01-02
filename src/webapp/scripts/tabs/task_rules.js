/*
=============================================
Config > Task Rules & Beesmas
=============================================
The rules are saved in the profile as task_rules (by task id) and task_groups (by group name).
src/modules/task_rules.py decides what they mean; keep supportedRuleKeys() in step with it.
*/

const TASK_RULE_WINDOW = ["when", "from", "to"];
const TASK_RULE_LIMITS = ["cooldown_mins", "per_hour", "per_session"];
const TASK_RULE_RETRIES = ["retry_wait_mins", "max_retries"];
const TASK_RULE_TRIGGERS = ["before_gather", "after_convert"];
const ALL_TASK_RULES = [...TASK_RULE_WINDOW, ...TASK_RULE_LIMITS, ...TASK_RULE_RETRIES, ...TASK_RULE_TRIGGERS];

// The editor that is open: {kind: "task" or "group", id}
let openRuleEditor = null;

function supportedRuleKeys(taskId) {
  if (["stinger_hunt", "mondo_buff", "auto_field_boost"].includes(taskId)) return [];
  if (taskId === "planters" || taskId.startsWith("quest_")) return TASK_RULE_WINDOW;
  if (taskId.startsWith("gather_")) return [...TASK_RULE_WINDOW, ...TASK_RULE_LIMITS, "after_convert"];
  if (taskId.startsWith("collect_") && taskId !== "collect_sprouts") return ALL_TASK_RULES;
  return [...TASK_RULE_WINDOW, ...TASK_RULE_LIMITS, ...TASK_RULE_TRIGGERS];
}

function taskRuleName(taskId) {
  const match = /^(gather|collect|kill|quest|badge)_(.+)$/.exec(taskId);
  const name = toTitleCase((match ? match[2] : taskId).replaceAll("_", " "));
  return match ? `${toTitleCase(match[1])}: ${name}` : name;
}

// One readable line for a set of rules.
function describeTaskRules(rules) {
  const parts = [];
  if (rules.when === "day") parts.push("day only");
  if (rules.when === "night") parts.push("night only");
  if ((rules.from || rules.to) && (rules.from || "00:00") !== (rules.to || "00:00")) {
    parts.push(`from ${rules.from || "00:00"} to ${rules.to || "00:00"}`);
  }
  if (rules.cooldown_mins) parts.push(`${rules.cooldown_mins} min between runs`);
  if (rules.per_hour) parts.push(`up to ${rules.per_hour} an hour`);
  if (rules.per_session) parts.push(`up to ${rules.per_session} a session`);
  if (rules.max_retries !== undefined) parts.push(`${rules.max_retries} ${rules.max_retries === 1 ? "retry" : "retries"}`);
  if (rules.retry_wait_mins) parts.push(`${rules.retry_wait_mins} min before a retry`);
  if (rules.before_gather) parts.push("right before a gather");
  if (rules.after_convert) parts.push("right after converting");
  const text = parts.join(", ");
  return text ? text[0].toUpperCase() + text.slice(1) : "No limits";
}

function ruleElement(tag, properties = {}, ...children) {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...children.filter((child) => child !== null));
  return element;
}

function ruleButton(text, onClick) {
  return ruleElement("button", { type: "button", className: "bar-button", textContent: text, onclick: onClick });
}

function ruleSelect(options, value) {
  const select = ruleElement("select", { className: "textbox tool-select" }, ...options.map(([optionValue, label]) =>
    ruleElement("option", { value: optionValue, textContent: label })));
  select.value = value;
  return select;
}

function ruleField(label, control, key) {
  if (key) control.dataset.rule = key;
  return ruleElement("label", { className: "task-rule-field" }, ruleElement("span", { textContent: label }), control);
}

// The inputs for the rules in `keys`. A blank one is not saved, so a task takes its group's value.
function ruleEditorFields(rules, keys, blank) {
  const number = (label, key, min = 0) => ruleField(label, ruleElement("input", { className: "textbox",
    type: "number", min, step: 1, value: rules[key] ?? "", placeholder: blank,
  }), key);
  const yesNo = (label, key) => ruleField(label,
    ruleSelect([["", blank], ["yes", "Yes"], ["no", "No"]], rules[key] === undefined ? "" : rules[key] ? "yes" : "no"), key);
  const time = (label, key) => ruleField(label, ruleElement("input", { className: "textbox", type: "time", value: rules[key] || "" }), key);
  const fields = {
    when: () => ruleField("Day or night",
      ruleSelect([["", blank], ["any", "Either"], ["day", "Day only"], ["night", "Night only"]], rules.when || ""), "when"),
    from: () => time("Not before", "from"),
    to: () => time("Not after", "to"),
    cooldown_mins: () => number("Minutes between runs", "cooldown_mins"),
    per_hour: () => number("Most runs an hour", "per_hour"),
    per_session: () => number("Most runs a session", "per_session"),
    retry_wait_mins: () => number("Minutes before a retry", "retry_wait_mins"),
    max_retries: () => number("Retries before giving up", "max_retries"),
    before_gather: () => yesNo("Run right before the next gather", "before_gather"),
    after_convert: () => yesNo("Only right after converting", "after_convert"),
  };
  return keys.map((key) => fields[key]());
}

function readRuleEditor(editor) {
  const rules = {};
  for (const input of editor.querySelectorAll("[data-rule]")) {
    const key = input.dataset.rule;
    if (["per_hour", "per_session", "max_retries"].includes(key)) {
      const count = Number(input.value);
      if (input.validity.badInput || !Number.isSafeInteger(count) || count < 0) {
        alert("Enter a whole number of 0 or more, or leave the field blank.");
        input.focus();
        return null;
      }
    }
    if (input.value === "") continue;
    if (key === "group" || key === "when" || key === "from" || key === "to") rules[key] = input.value;
    else if (TASK_RULE_TRIGGERS.includes(key)) rules[key] = input.value === "yes";
    else rules[key] = Math.max(0, Number(input.value));
  }
  return rules;
}

// Edits queue up, so that a second click cannot save over the first.
let taskRuleEdits = Promise.resolve();

// Change the saved rules on top of what is in the profile now, then redraw.
function editTaskRules(setting, change) {
  const edit = taskRuleEdits.then(async () => {
    const settings = await loadAllSettings();
    const value = { ...(settings[setting] || {}) };
    change(value);
    if (await saveSettingValue("profile", setting, value)) {
      openRuleEditor = null;
      await loadTaskRules();
    }
  });
  taskRuleEdits = edit.catch(() => {});
  return edit;
}

function taskRuleEditor(kind, id, saved, groups) {
  const editor = ruleElement("div", { className: "task-rule-editor" });
  const isTask = kind === "task";
  const names = Object.keys(groups);
  if (isTask && names.length) {
    editor.append(ruleField("Group",
      ruleSelect([["", "No group"], ...names.map((name) => [name, name])], groups[saved.group] ? saved.group : ""), "group"));
  }
  const keys = isTask ? supportedRuleKeys(id) : ALL_TASK_RULES;
  editor.append(...ruleEditorFields(saved, keys, isTask && names.length ? "From group" : "Not set"));

  const notes = [];
  if (isTask && names.length) notes.push("A blank field uses the group's value. Enter 0 to lift a group's cooldown, retry wait or run limit.");
  if (!isTask) notes.push("Each task takes only the rules that apply to it.");
  if (keys.includes("when")) notes.push("Night is what the macro detects in game. Times are this computer's clock.");
  if (keys.includes("before_gather")) notes.push("A task set to run before a gather waits until something gathers.");
  editor.append(...notes.map((note) => ruleElement("p", { textContent: note })));

  editor.append(ruleElement("div", { className: "task-rule-actions" },
    ruleButton("Save Rules", () => {
      const rules = readRuleEditor(editor);
      if (!rules) return;
      editTaskRules(isTask ? "task_rules" : "task_groups", (all) => {
        if (isTask && !Object.keys(rules).length) delete all[id];
        else all[id] = rules;
      });
    }),
    ruleButton("Cancel", () => {
      openRuleEditor = null;
      loadTaskRules();
    })));
  return editor;
}

function taskRuleRow(kind, id, title, summary, remove, saved, groups) {
  const isOpen = openRuleEditor?.kind === kind && openRuleEditor.id === id;
  return ruleElement("li", { className: "task-rule" },
    ruleElement("div", { className: "task-rule-head" },
      ruleElement("div", { className: "task-rule-text" },
        ruleElement("strong", { textContent: title }),
        ruleElement("span", { textContent: summary })),
      isOpen ? null : ruleButton("Edit", () => {
        openRuleEditor = { kind, id };
        loadTaskRules();
      }),
      ruleButton(kind === "task" ? "Remove" : "Delete", remove)),
    isOpen ? taskRuleEditor(kind, id, saved, groups) : null);
}

async function loadTaskRules() {
  const root = document.getElementById("taskrules");
  if (!root) return;
  const settings = await loadAllSettings();
  const rules = settings.task_rules || {};
  const groups = settings.task_groups || {};
  const openTask = openRuleEditor?.kind === "task" ? openRuleEditor.id : null;

  const taskIds = Object.keys(rules);
  if (openTask && !rules[openTask]) taskIds.push(openTask);
  const taskRows = taskIds.map((id) => {
    const own = rules[id] || {};
    const group = groups[own.group];
    const supported = supportedRuleKeys(id);
    const effective = Object.fromEntries(Object.entries({ ...group, ...own }).filter(([key]) => supported.includes(key)));
    return taskRuleRow("task", id, taskRuleName(id),
      (group ? `In ${own.group}. ` : "") + describeTaskRules(effective),
      () => editTaskRules("task_rules", (all) => delete all[id]), own, groups);
  });

  const picker = ruleSelect([["", "Choose a task to add rules to"],
    ...(settings.task_priority_order || [])
      .filter((id) => !id.startsWith("slot:") && !rules[id] && id !== openTask && supportedRuleKeys(id).length && !taskOutOfSeason(id, settings))
      .map((id) => [id, taskRuleName(id)])], "");
  picker.setAttribute("aria-label", "Add rules to a task");
  picker.onchange = () => {
    openRuleEditor = { kind: "task", id: picker.value };
    loadTaskRules();
  };

  const groupRows = Object.keys(groups).map((name) => {
    const members = Object.values(rules).filter((own) => own.group === name).length;
    return taskRuleRow("group", name, name,
      `${members} ${members === 1 ? "task" : "tasks"}. ${describeTaskRules(groups[name])}`,
      () => {
        if (!confirm(`Delete the group "${name}"? Its tasks keep their own rules.`)) return;
        editTaskRules("task_groups", (all) => delete all[name]);
        // or a later group of the same name would take these tasks back
        editTaskRules("task_rules", (all) => {
          for (const [id, own] of Object.entries(all)) {
            if (own.group !== name) continue;
            delete own.group;
            if (!Object.keys(own).length) delete all[id];
          }
        });
      }, groups[name], groups);
  });

  const groupName = ruleElement("input", { className: "textbox", type: "text", maxLength: 40, placeholder: "New group name" });
  groupName.setAttribute("aria-label", "New group name");
  const addGroup = () => {
    const name = groupName.value.trim();
    if (!name || name === "__proto__" || Object.hasOwn(groups, name)) return groupName.focus();
    editTaskRules("task_groups", (all) => (all[name] = {})).then(() => {
      openRuleEditor = { kind: "group", id: name };
      loadTaskRules();
    });
  };
  groupName.onkeydown = (event) => {
    if (event.key === "Enter") addGroup();
  };

  root.replaceChildren(
    ruleElement("div", { className: "standard-container task-rules" },
      ruleElement("h2", { textContent: "Task Rules" }),
      ruleElement("p", { textContent: "Limit when a task runs and how often. A task without rules follows the priority order as usual." }),
      picker,
      ruleElement("ul", {}, ...taskRows)),
    ruleElement("div", { className: "standard-container task-rules" },
      ruleElement("h2", { textContent: "Groups" }),
      ruleElement("p", { textContent: "Rules that several tasks share. A task's own rule wins over its group's." }),
      ruleElement("div", { className: "task-rule-new-group" }, groupName, ruleButton("Add Group", addGroup)),
      ruleElement("ul", {}, ...groupRows)));
}

$("#config-placeholder").on("click", "#config-rules", () => {
  openRuleEditor = null;
});
