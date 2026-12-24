//the Sticker Stack keep list: a searchable chip for every sticker, grouped by type

async function buildStickerKeepList() {
  const list = document.getElementById("sticker_stack_keep");
  if (!list || list.childElementCount) return;
  let groups;
  try {
    groups = await eel.getStickerNames()();
  } catch (error) {
    console.error("Could not load the sticker list", error);
    return;
  }
  if (list.childElementCount) return;

  for (const [group, names] of Object.entries(groups)) {
    const chips = document.createElement("div");
    chips.innerHTML = buildInput("sticker_stack_keep_group", {
      name: "multicheck",
      variant: "stickers",
      data: names.map((name) => ({
        value: name,
        label: name,
        image: `assets/stickers/${name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.png`,
      })),
      triggerFunction: "saveStickerKeepList()",
    });
    list.insertAdjacentHTML("beforeend", `<div class="sticker-keep-group">${group}</div>`);
    list.append(...chips.firstElementChild.children);
  }

  list.insertAdjacentHTML("beforebegin", `
    <div class="sticker-keep-toolbar">
      <input type="search" class="poppins-regular textbox" placeholder="Search stickers" aria-label="Search stickers" autocomplete="off" oninput="filterStickerKeepList(this.value)">
      <button type="button" class="purple-button" onclick="clearStickerKeepList()">Deselect All</button>
    </div>
    <p class="sticker-keep-summary" id="sticker-keep-summary" aria-live="polite"></p>`);
}

function showKeptStickers() {
  const summary = document.getElementById("sticker-keep-summary");
  if (!summary) return;
  const names = Array.from(document.querySelectorAll("#sticker_stack_keep input:checked"))
    .map((input) => input.parentElement.textContent.trim());
  summary.textContent = names.length ? `Keeping ${names.length}: ${names.join(", ")}` : "Keeping none";
}

function saveStickerKeepList() {
  showKeptStickers();
  saveSetting(document.getElementById("sticker_stack_keep"), "profile");
}

function filterStickerKeepList(query) {
  const needle = query.trim().toLowerCase();
  let heading = null;
  for (const child of document.getElementById("sticker_stack_keep").children) {
    if (child.classList.contains("sticker-keep-group")) {
      heading = child;
      heading.hidden = true;
      continue;
    }
    child.hidden = !child.textContent.toLowerCase().includes(needle);
    if (!child.hidden && heading) heading.hidden = false;
  }
}

function clearStickerKeepList() {
  document.querySelectorAll("#sticker_stack_keep input:checked").forEach((input) => (input.checked = false));
  saveStickerKeepList();
}
