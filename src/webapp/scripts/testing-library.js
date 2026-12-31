// The base channel and enabled tests belong to the installation, including when profiles change.
window.fuzzyFeatures = {};

async function changeUpdateChannel(control) {
  const channel = getDropdownValue(control);
  try {
    await finishSettingSaves();
    window.updateProgress(0, "Checking " + channel);
    const result = await eel.update(channel)();
    if (result?.error) alert(result.error);
  } finally {
    setDropdownValue(control, (await eel.getUpdateState()()).channel);
    window.updateButtonReset();
  }
}

let libraryInitialized = false;
async function initializeTestingLibrary() {
  const state = await eel.getUpdateState()();
  setDropdownValue(document.getElementById("installation_channel"), state.channel);
  const build = state.build || {};
  const revision = build.commit ? " · " + build.commit.slice(0, 7) : "";
  const version = build.label || build.version || "";
  const enabled = state.enabled.length ? " · " + state.enabled.join(", ") : " · No tests enabled";
  document.getElementById("test_summary").textContent = version + (build.label?.startsWith("Nightly") ? "" : revision) + enabled;
  if (libraryInitialized) return;
  libraryInitialized = true;
  const label = document.getElementById("version");
  if (state.enabled.length) {
    label.dataset.tests = " · " + state.enabled.length + (state.enabled.length === 1 ? " test" : " tests");
    label.textContent += label.dataset.tests;
  }
  label.title = document.getElementById("test_summary").textContent;
  // The main tabs load independently. Don't acknowledge a working update until their controls exist.
  const ready = () => ["tools-autoclicker", "gather-settings", "config-tab", "start-btn", "home-placeholder"]
    .every(id => document.getElementById(id)?.childElementCount);
  if (!ready()) {
    await new Promise(resolve => {
      const observer = new MutationObserver(() => {
        if (ready()) {
          observer.disconnect();
          resolve();
        }
      });
      observer.observe(document.body, { childList: true, subtree: true });
    });
  }
  try {
    for (const panel of await eel.getFeaturePanels()()) {
      if (panel.css) {
        const style = document.createElement("style");
        style.textContent = panel.css;
        document.head.appendChild(style);
      }
      if (panel.js) {
        const script = document.createElement("script");
        script.textContent = panel.js;
        document.body.appendChild(script);
        await window.fuzzyFeatures[panel.id](panel.html || "");
      }
    }
    await eel.confirmUpdateStartup()();
  } catch (error) {
    console.error(error);
    alert("A test could not open. Close Fuzzy and use Recover to disable tests or restore your last version.");
    return;
  }
  if (state.open) {
    document.getElementById("config-tab").click();
    switchConfigTab(document.getElementById("config-updates"));
    if (state.open !== "updates") openTestingLibrary();
  }
}

function testConflict(item, chosen, library) {
  if (item.reason) return item.reason;
  const selected = library.tests.filter(other => chosen.has(other.code) && other.id !== item.id)
    .concat(library.bundled || []);
  const ids = new Set([...selected.map(other => other.id), item.id]);
  const missing = (item.requires || []).find(id => !ids.has(id));
  if (missing) return "Enable " + (library.tests.find(t => t.id === missing)?.name || missing) + " first.";
  const conflict = selected.find(other => (item.conflicts || []).includes(other.id)
    || (other.conflicts || []).includes(item.id)
    || (other.exclusive || []).some(key => (item.exclusive || []).includes(key)));
  if (conflict && !conflict.code) return "Conflicts with the built-in " + conflict.name + ".";
  if (conflict) return "Turn off " + conflict.name + " to use this test.";
  const group = library.blocked.find(group => group.every(id => ids.has(id)));
  if (group) return "Cannot run together: " + group.map(id => library.tests.find(t => t.id === id)?.name || id).join(", ");
  return "";
}

function matchingTests(tests, query, chosen) {
  const search = query.trim().toUpperCase();
  const commit = /^[A-F0-9]{7,40}$/.test(search);
  const visible = tests.filter(t => chosen.has(t.code) || t.installed ||
    (t.visibility === "public" && !t.withdrawn) || t.code === search || t.prefix === search ||
    (commit && t.commit.toUpperCase().startsWith(search)));
  if (commit) {
    const results = visible.filter(t => t.commit.toUpperCase().startsWith(search));
    return new Set(results.map(t => t.commit)).size > 1 ? [] : results;
  }
  const exact = visible.find(t => t.code === search);
  if (exact) return [exact];
  const latest = new Map();
  for (const t of visible) {
    const previous = latest.get(t.id);
    if (!previous || (previous.reason && !t.reason) ||
        (!!previous.reason === !!t.reason && +t.code.split("-").pop() > +previous.code.split("-").pop())) {
      latest.set(t.id, t);
    }
  }
  return visible.filter(t => (t === latest.get(t.id) || chosen.has(t.code) || t.installed)
    && (t.name.toUpperCase().includes(search) || t.code.includes(search)));
}

async function openTestingLibrary() {
  if (document.getElementById("testing-library")) return;
  const overlay = document.createElement("div");
  overlay.id = "testing-library";
  overlay.className = "modal-overlay";
  overlay.innerHTML = `
    <section class="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="library-title">
      <div class="library-header">
        <h3 id="library-title">Testing Library</h3>
        <button class="library-close" aria-label="Close" title="Close">×</button>
      </div>
      <div class="library-catalog">
        <p>Choose tests to run together in this macro. Apply your changes to restart with the same profiles.</p>
        <div class="profiles-toolbar">
          <input type="search" class="textbox profiles-filter-input" aria-label="Search tests or enter a tester code" placeholder="Search tests or enter a tester code" autocomplete="off" spellcheck="false">
          <span class="profiles-count" aria-live="polite"></span>
        </div>
        <div class="profile-list"></div>
        <div class="library-actions">
          <div role="status">Checking for tests…</div>
          <button class="bar-button" disabled>Turn all off</button>
          <button class="purple-button" disabled>Apply &amp; Restart</button>
        </div>
      </div>
      <div class="library-details" hidden></div>
    </section>`;
  const find = selector => overlay.querySelector(selector);
  const input = find("input"), rows = find(".profile-list"), count = find(".profiles-count");
  const status = find('[role="status"]'), apply = find(".purple-button"), clear = find(".bar-button");
  const catalog = find(".library-catalog"), details = find(".library-details");
  const previous = document.activeElement;
  const app = document.querySelector(".app-container");
  document.body.appendChild(overlay);
  app.inert = true;
  input.focus();
  let busy = false;
  const close = () => {
    if (busy) return;
    app.inert = false;
    overlay.remove();
    previous?.focus();
  };
  const back = () => {
    details.hidden = true;
    catalog.hidden = false;
    input.focus();
  };
  find(".library-close").onclick = close;
  overlay.onclick = e => { if (e.target === overlay) close(); };
  overlay.onkeydown = e => {
    if (e.key === "Escape") {
      e.preventDefault();
      if (details.hidden) close(); else back();
    }
  };
  let library;
  try {
    library = await eel.getTestingLibrary()();
  } catch (error) {
    status.textContent = "Could not open the Testing Library. Close it and try again.";
    return;
  }
  if (library.error) {
    status.textContent = library.error;
    return;
  }
  const chosen = new Set(library.enabled);
  for (const t of library.tests) t.installed = chosen.has(t.code);
  let matches = [];

  function toggle(item) {
    if (busy) return;
    if (!chosen.delete(item.code)) {
      for (const other of library.tests) if (other.id === item.id) chosen.delete(other.code);
      chosen.add(item.code);
    }
    render();
  }

  function show(item) {
    const selected = chosen.has(item.code);
    const reason = testConflict(item, chosen, library);
    const sections = [
      ["What changed", item.changes || item.summary],
      ["What to test", item.instructions], ["Known issues", Array.isArray(item.issues) ? item.issues.join(" ") : item.issues], ["Compatibility", reason],
    ].filter(([, text]) => text);
    details.innerHTML = `
      <h3>${escapeHtml(item.name)}</h3>
      <p>${escapeHtml(item.code)} · ${escapeHtml(item.commit.slice(0, 7))} · ${Math.ceil(item.size / 1024)} KB</p>
      ${sections.map(([label, text]) => `<strong>${label}</strong><p>${escapeHtml(text)}</p>`).join("")}
      <div class="library-actions">
        <button class="bar-button">Back to library</button>
        <button class="purple-button" ${reason && !selected ? "disabled" : ""}>${selected ? "Turn off" : "Turn on"}</button>
      </div>`;
    catalog.hidden = true;
    details.hidden = false;
    details.querySelector(".bar-button").onclick = back;
    details.querySelector(".purple-button").onclick = () => { toggle(item); back(); };
    details.querySelector(".bar-button").focus();
  }

  function render() {
    matches = matchingTests(library.tests, input.value, chosen);
    count.textContent = matches.length + (matches.length === 1 ? " test" : " tests") + (input.value ? " found" : " available");
    rows.replaceChildren();
    if (!matches.length) {
      const query = input.value.trim().toLowerCase();
      if (query === "latest") {
        rows.textContent = "Choose Nightly under Update Channel for the latest checked build from main.";
      } else if (/^[a-f0-9]{7,40}$/.test(query)) {
        rows.textContent = "No unique published commit found. Try a longer ID or a test code.";
      } else {
        rows.textContent = query ? "No matching tests. Check the code or try another name." : "No public tests available.";
      }
    }
    matches.forEach((t, i) => {
      const selected = chosen.has(t.code);
      const reason = testConflict(t, chosen, library);
      const row = document.createElement("div");
      row.className = "profile-item" + (selected ? " active" : "");
      const icon = /^[a-z0-9_]+$/.test(t.icon) && t.icon ? "assets/items/" + t.icon + ".png" : "assets/general/icon.png";
      row.innerHTML = `
        <button class="library-more" title="View test details">
          <img alt="" src="${icon}">
          <span><span class="profile-item-name">${escapeHtml(t.name)} ›</span>
          <small>${escapeHtml(reason || t.summary)}</small></span>
          <span class="library-code">${escapeHtml(t.code)}</span>
        </button>
        ${switchHTML("library-switch-" + i, escapeHtml(t.name), "")}`;
      const check = row.querySelector("input");
      check.checked = selected;
      check.disabled = !selected && !!reason;
      check.onchange = () => {
        toggle(t);
        document.getElementById("library-switch-" + i)?.focus({ preventScroll: true });
      };
      row.querySelector("button").onclick = () => show(t);
      row.querySelector("img").onerror = e => { e.target.onerror = null; e.target.src = "assets/general/icon.png"; };
      rows.appendChild(row);
    });
    const selected = library.tests.filter(t => chosen.has(t.code));
    const invalid = selected.map(t => testConflict(t, chosen, library)).find(Boolean);
    const bytes = selected.reduce((sum, t) => sum + (t.cached ? 0 : t.size), 0);
    const changed = chosen.size !== library.enabled.length || library.enabled.some(code => !chosen.has(code));
    const unknown = selected.length !== chosen.size;
    clear.disabled = !chosen.size;
    apply.disabled = !changed || !!invalid || unknown;
    status.textContent = unknown ? "A test was retired. Turn all off to reset your selection." : invalid ||
      (library.warning && !changed ? library.warning : chosen.size + " selected · " +
      (bytes ? Math.ceil(bytes / 1024) + " KB to download" : "No download needed"));
  }
  input.oninput = render;
  input.onkeydown = e => { if (e.key === "Enter" && matches.length === 1) show(matches[0]); };
  clear.onclick = () => { chosen.clear(); input.value = ""; render(); };
  apply.onclick = async () => {
    if (busy || apply.disabled) return;
    const names = Array.from(chosen).join(", ") || "All tests off";
    if (!confirm("Apply this selection and restart Fuzzy Macro?\n\n" + names + "\n\nYour settings will be backed up first.")) return;
    busy = true;
    rows.inert = true;
    input.disabled = clear.disabled = apply.disabled = true;
    status.textContent = "Preparing tests…";
    try {
      await finishSettingSaves();
      const result = await eel.applyTests([...chosen], library.sequence, library.enabled)();
      if (result.ok) {
        status.textContent = "Restarting Fuzzy Macro…";
        return;
      }
      throw new Error(result.error);
    } catch (error) {
      busy = false;
      rows.inert = input.disabled = false;
      render();
      status.textContent = error.message;
    }
  };
  render();
}
