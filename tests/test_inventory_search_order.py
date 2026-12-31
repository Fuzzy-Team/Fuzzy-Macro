"""Tests for fixed-order BSS inventory bottom-up scrolling and missing-item early exit."""
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.macro import inventory


def _box(text, y=40, x=10):
    return ([(x, y), (x + 120, y), (x + 120, y + 24), (x, y + 24)], (text, 0.99))


def _distinct_page(seed):
    """Return a PIL image with a distinct average_hash for each integer seed."""
    arr = np.zeros((160, 310, 3), dtype=np.uint8)
    # Paint a unique stripe pattern per seed so average_hash differs across pages.
    for bit in range(8):
        if (seed + 1) & (1 << bit):
            y0 = bit * 20
            arr[y0:y0 + 18, (bit * 35) % 240:(bit * 35) % 240 + 70] = 255
    return Image.fromarray(arr)


def _distinct_np_strip(seed, height=720):
    """Return a BGRA numpy strip with a distinct average_hash for each integer seed."""
    arr = np.zeros((height, 100, 4), dtype=np.uint8)
    arr[:, :, 3] = 255
    for bit in range(8):
        if (seed + 1) & (1 << bit):
            y0 = 15 + bit * 22
            arr[y0:y0 + 18, 10:90, :3] = 255
    return arr


@pytest.mark.parametrize("item, expected_dir", [
    ("ticket", "down"),
    ("gumdrops", "down"),
    ("whirligig", "down"),
    ("field dice", "down"),
    ("smooth dice", "down"),
    ("loaded dice", "down"),
    ("jelly beans", "down"),
    ("glitter", "down"),
    ("red extract", "down"),
    ("blue extract", "down"),
    ("enzymes", "down"),
    ("oil", "down"),
    ("magic bean", "down"),
    ("treat", "down"),
    ("sunflower seed", "down"),
    ("strawberry", "down"),
    ("blueberry", "down"),
    ("white drive", "down"),
    ("comforting vial", "up"),
    ("pink balloon", "up"),
    ("soft wax", "up"),
    ("turpentine", "up"),
    ("paperplanter", "up"),
    ("ticket planter", "up"),
    ("stickerplanter", "up"),
    ("plasticplanter", "up"),
    ("blueclayplanter", "up"),
    ("heattreatedplanter", "up"),
    ("hydroponicplanter", "up"),
    ("petalplanter", "up"),
    ("planterofplentyplanter", "up"),
    ("the planter of plenty", "up"),
    ("basic egg", "up"),
    ("royal jelly", "up"),
    ("star jelly", "up"),
    ("unknown future item", "down"),
])
def test_inventory_search_direction_splits_top_and_bottom_halves(item, expected_dir):
    assert inventory.inventorySearchDirection(item) == expected_dir


@pytest.mark.parametrize("raw, expected_key", [
    ("Soft Wax x12", "softwax"),
    ("Soft Wax 12", "softwax"),
    ("SoftWaxx12", "softwax"),
    ("SoftWax12", "softwax"),
    ("Hard Wax x3,456", "hardwax"),
    ("Field Dice x1,024", "fielddice"),
    ("Plastic Planter x1", "plasticplanter"),
    ("7-Pronged Cog x1", "7prongedcog"),
    ("Treatx50", "treat"),
])
def test_normalize_inventory_title_preserves_wax_x_and_strips_counts(raw, expected_key):
    assert inventory._normalizeInventoryTitle(raw) == expected_key
    assert inventory.inventoryItemTier(raw) is not None


def test_truncated_ticket_never_falsely_triggers_bottom_up_early_exit():
    # Tier 0 ("Ticket") is excluded as an early-exit landmark so a truncated "Ticket Planter"
    # row cannot trick a bottom-up planter search into thinking it reached the top of the list.
    assert inventory.InventoryMixin._isPagePastTargetTier([_box("Ticket")], 10, "up") is False

    # A split "Ticket" + "Planter" row merges to Tier 10 ("ticketplanter"), not past Tier 10.
    split_row = [
        ([(10, 40), (70, 40), (70, 64), (10, 64)], ("Ticket", 0.99)),
        ([(75, 40), (160, 40), (160, 64), (75, 64)], ("Planter", 0.99)),
    ]
    assert inventory.InventoryMixin._isPagePastTargetTier(split_row, 10, "up") is False

    # Mixed boundary page (Tier 9 Soft Wax + Tier 10 Plastic Planter) is NOT strictly past Tier 10.
    mixed = [_box("Soft Wax x5", y=20), _box("Plastic Planter x1", y=90)]
    assert inventory.InventoryMixin._isPagePastTargetTier(mixed, 10, "up") is False
    # Mixed boundary page (Tier 3 Glitter + Tier 5 Treat) is NOT strictly past Tier 3 going down.
    mixed_down = [_box("Glitter x2", y=20), _box("Treat x50", y=90)]
    assert inventory.InventoryMixin._isPagePastTargetTier(mixed_down, 3, "down") is False


def _make_inventory_host(monkeypatch, pages_top_to_bottom, template=None, template_pages=None):
    """Build a fake scrollable inventory where page 0 is the top and page N-1 is the bottom."""
    n = len(pages_top_to_bottom)
    state = SimpleNamespace(index=0, scrolls=[], ocr_calls=0, webhooks=[])
    template_pages = template_pages or {}

    def fake_scroll(clicks, pause=False):
        state.scrolls.append(clicks)
        if clicks >= 50:
            state.index = 0
        elif clicks <= -50:
            state.index = n - 1
        elif clicks > 0:
            state.index = max(0, state.index - 1)
        elif clicks < 0:
            state.index = min(n - 1, state.index + 1)

    def fake_shot_pil(*args):
        img = _distinct_page(state.index)
        img._page_idx = state.index
        return img

    def fake_shot_np(x, y, w, h):
        strip = _distinct_np_strip(state.index, height=h)
        if template is not None and state.index in template_pages:
            top = template_pages[state.index]
            strip[top:top + template.shape[0], 10:10 + template.shape[1], :3] = template
        return strip

    def fake_ocr(img):
        state.ocr_calls += 1
        idx = getattr(img, "_page_idx", state.index)
        labels = pages_top_to_bottom[idx]
        return [_box(label, y=40 + i * 50) for i, label in enumerate(labels)]

    monkeypatch.setattr(inventory.time, "sleep", lambda s: None)
    monkeypatch.setattr(inventory, "sleep", lambda s: None)
    monkeypatch.setattr(inventory, "is_stopped", lambda: False)
    monkeypatch.setattr(inventory, "mouse", SimpleNamespace(
        moveTo=lambda *a, **k: None, click=lambda: None, scroll=fake_scroll))
    monkeypatch.setattr(inventory, "mssScreenshot", fake_shot_pil)
    monkeypatch.setattr(inventory, "mssScreenshotNP", fake_shot_np)
    monkeypatch.setattr(inventory.ocr, "ocrRead", fake_ocr)

    class Host(inventory.InventoryMixin):
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=900, multi=1)
        run = None
        logger = SimpleNamespace(webhook=lambda *a, **k: state.webhooks.append(a))

        def inventoryInteraction(self):
            return nullcontext()

        def toggleInventory(self, mode):
            pass

        def checkPauseAndWait(self, stop_event=None):
            return False

        def adjustImage(self, folder, name):
            if template is None:
                raise FileNotFoundError(name)
            return template

    host = Host()
    host.state = state
    return host


FULL_INVENTORY_PAGES = [
    ["Ticket x500", "Gumdrops x200"],                 # 0  (Tier 0-1)
    ["Coconut x50", "Stinger x30"],                   # 1  (Tier 1)
    ["Field Dice x25", "Smooth Dice x5"],             # 2  (Tier 2)
    ["Red Extract x40", "Blue Extract x40"],          # 3  (Tier 3) - Glitter missing!
    ["Glue x20", "Oil x20"],                          # 4  (Tier 3)
    ["Magic Bean x10", "Cloud Vial x5"],              # 5  (Tier 4)
    ["Treat x10000", "Sunflower Seed x500"],          # 6  (Tier 5)
    ["Strawberry x400", "Pineapple x300"],            # 7  (Tier 5)
    ["Blueberry x600", "Bitterberry x100"],           # 8  (Tier 5)
    ["White Drive x5", "Red Drive x5"],               # 9  (Tier 6)
    ["Comforting Vial x2", "Refreshing Vial x2"],     # 10 (Tier 7)
    ["Pink Balloon x3", "Red Balloon x2"],            # 11 (Tier 8)
    ["Soft Wax x20", "Hard Wax x10"],                 # 12 (Tier 9)
    ["Caustic Wax x3", "Swirled Wax x2"],             # 13 (Tier 9)
    ["Paper Planter x5", "Plastic Planter x1"],       # 14 (Tier 10) - Blue Clay Planter missing!
    ["Candy Planter x1", "Petal Planter x1"],         # 15 (Tier 10)
    ["Basic Egg x1", "Royal Jelly x500"],             # 16 (Tier 11)
]


def test_bottom_up_template_search_finds_planter_from_bottom_in_few_steps(monkeypatch):
    template = np.random.default_rng(7).integers(0, 255, (40, 60, 3), np.uint8)
    host = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES, template=template, template_pages={14: 90})

    pos = host._findItemInInventory("plasticplanter")
    assert pos == (40, 170)
    # Jumped to bottom (-100) and scrolled UP (+2) only twice (pages 16 -> 15 -> 14).
    assert any(c == -100 for c in host.state.scrolls)
    step_scrolls = [c for c in host.state.scrolls if abs(c) == 2]
    assert step_scrolls == [2, 2]
    # Fast-found planters (within EARLY_EXIT_CHECK_INTERVAL) do zero full-page OCR calls:
    # only the single _rowNamesItem verification call runs.
    assert host.state.ocr_calls == 1


def test_missing_top_item_exits_early_in_template_and_text_and_find_by_name(monkeypatch):
    # 1. Image-match search for missing Glitter (Tier 3): exits shortly after entering Tiers 4-5.
    template = np.random.default_rng(9).integers(0, 255, (40, 60, 3), np.uint8)
    host_img = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES, template=template)
    assert host_img._findItemInInventory("glitter") is None
    img_steps = [c for c in host_img.state.scrolls if abs(c) == 2]
    assert all(c == -2 for c in img_steps)
    # Must stop well before scrolling all 17 pages + 3 unchanged frames.
    assert len(img_steps) <= 9

    # 2. OCR text search for missing Glitter (Tier 3): exits after 2 consecutive pages past Tier 3 (pages 5, 6).
    host_txt = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES)
    assert host_txt._findItemInInventoryByText("glitter") is None
    txt_steps = [c for c in host_txt.state.scrolls if abs(c) == 2]
    assert txt_steps == [-2] * 6  # pages 0..6 (page 5 = 1st past, page 6 = 2nd past -> break)
    assert host_txt.state.ocr_calls == 7  # 1 OCR call per visited page, 0 extra calls

    # 3. Discord findItemByName for missing Glitter: same fast early exit.
    host_find = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES)
    assert host_find.findItemByName("Glitter") is None
    find_steps = [c for c in host_find.state.scrolls if abs(c) == 2]
    assert find_steps == [-2] * 6


def test_missing_planter_starts_from_bottom_and_exits_early_at_waxes(monkeypatch):
    # Image-match search for missing Blue Clay Planter (Tier 10) starts at page 16 (bottom)
    # and stops as soon as it sees Tier 9 waxes (pages 13, 12) instead of scrolling all the way to page 0.
    template = np.random.default_rng(11).integers(0, 255, (40, 60, 3), np.uint8)
    host_img = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES, template=template)
    assert host_img._findItemInInventory("blueclayplanter") is None
    assert any(c == -100 for c in host_img.state.scrolls)
    img_steps = [c for c in host_img.state.scrolls if abs(c) == 2]
    assert all(c == 2 for c in img_steps)
    assert len(img_steps) <= 6

    # OCR text search for missing Blue Clay Planter exits on pages 13 -> 12 (only 4 scroll steps!).
    host_txt = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES)
    assert host_txt._findItemInInventoryByText("blueclayplanter") is None
    txt_steps = [c for c in host_txt.state.scrolls if abs(c) == 2]
    assert txt_steps == [2, 2, 2, 2]  # pages 16, 15, 14, 13 (1st past), 12 (2nd past -> break)


def test_single_glitched_past_tier_frame_does_not_abort_search(monkeypatch):
    # Simulate an OCR glitch on page 2 reading a Tier 5 item, followed by real Tier 3 Glitter on page 3.
    pages = [
        ["Ticket x10", "Gumdrops x5"],
        ["Field Dice x5"],
        ["Treat x100"],             # single-step glitch > Tier 3
        ["Red Extract x10"],        # back to Tier 3 -> resets pastTargetCount
        ["Glitter x4", "Glue x2"],  # found!
        ["Treat x100"],
        ["Strawberry x50"],
    ]
    host = _make_inventory_host(monkeypatch, pages)
    pos = host._findItemInInventoryByText("glitter")
    assert pos is not None


def test_unknown_item_still_scans_full_inventory_without_early_exit(monkeypatch):
    pages = list(FULL_INVENTORY_PAGES) + [["Mystery Future Relic x1"]]
    host = _make_inventory_host(monkeypatch, pages)
    pos = host._findItemInInventoryByText("Mystery Future Relic")
    assert pos is not None
    assert host.findItemByName("Mystery Future Relic")[0] == "Mystery Future Relic x1"


def test_tier_zero_search_on_mixed_tier0_tier1_page_does_not_early_exit():
    mixed_top = [_box("Ticket x500", y=20), _box("Gumdrops x200", y=90)]
    assert inventory.InventoryMixin._isPagePastTargetTier(mixed_top, 0, "down") is False
    past_top = [_box("Gumdrops x200", y=20), _box("Stinger x30", y=90)]
    assert inventory.InventoryMixin._isPagePastTargetTier(past_top, 0, "down") is True


def test_lagged_duplicate_frame_does_not_double_count_early_exit(monkeypatch):
    # A glitched page that repeats for one lagged scroll step (same hash) must only count once.
    pages = [
        ["Ticket x10", "Gumdrops x5"],
        ["Treat x100"],             # glitched Tier 5 frame
        ["Glitter x4", "Glue x2"],  # real target on next page
        ["Treat x100"],
        ["Strawberry x50"],
    ]
    host = _make_inventory_host(monkeypatch, pages)
    lagged = {"done": False}
    orig_scroll = inventory.mouse.scroll

    def lag_once(clicks, pause=False):
        if clicks == -2 and host.state.index == 1 and not lagged["done"]:
            lagged["done"] = True
            host.state.scrolls.append(clicks)
            return  # simulate one lagged frame: index stays on 1 (same hash)
        orig_scroll(clicks, pause)

    monkeypatch.setattr(inventory.mouse, "scroll", lag_once)
    pos = host._findItemInInventoryByText("glitter")
    assert pos is not None


def test_stalled_or_incomplete_bottom_jump_falls_back_to_top_down_and_finds_planter(monkeypatch):
    # Case 1: Bottom jump completely stalls at top (page 0) for 4 frames so reachedEdge is True at page 0.
    host_stalled = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES)
    orig_scroll = inventory.mouse.scroll

    def ignore_bottom_jump(clicks, pause=False):
        if clicks <= -50:
            host_stalled.state.scrolls.append(clicks)
            return  # stays stuck at page 0 (Ticket / Gumdrops)
        orig_scroll(clicks, pause)

    monkeypatch.setattr(inventory.mouse, "scroll", ignore_bottom_jump)
    pos = host_stalled._findItemInInventoryByText("plasticplanter")
    assert pos is not None
    # Recovered by switching to downward scroll (-2) and finding Plastic Planter at page 14.
    assert -2 in host_stalled.state.scrolls

    # Case 2: Same stalled bottom jump in the image-template path (_findItemInInventory) must
    # recover to top-down before breaking on unchanged frames, with zero false "Could not find" webhooks.
    template = np.random.default_rng(13).integers(0, 255, (40, 60, 3), np.uint8)
    host_img = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES, template=template, template_pages={14: 90})
    orig_img_scroll = inventory.mouse.scroll

    def ignore_bottom_jump_img(clicks, pause=False):
        if clicks <= -50:
            host_img.state.scrolls.append(clicks)
            return
        orig_img_scroll(clicks, pause)

    monkeypatch.setattr(inventory.mouse, "scroll", ignore_bottom_jump_img)
    pos_img = host_img._findItemInInventory("plasticplanter")
    assert pos_img == (40, 170)
    assert -2 in host_img.state.scrolls
    assert host_img.state.webhooks == []

    # Case 3: Bottom jump moves slowly and hits maxScrolls before confirming the bottom edge (reachedEdge=False).
    host_slow = _make_inventory_host(monkeypatch, FULL_INVENTORY_PAGES)
    monkeypatch.setattr(host_slow, "_openInventoryAtEdge", lambda *a, **k: False)
    monkeypatch.setattr(host_slow, "_scrollInventoryToEdge", lambda *a, **k: (setattr(host_slow.state, "index", 0), True)[1])
    pos2 = host_slow._findItemInInventoryByText("plasticplanter")
    assert pos2 is not None


def test_truncated_ticket_on_bottom_page_does_not_reverse_upward_scan(monkeypatch):
    # Tier 0 ("Ticket") alone must not look like a stalled top landing (could be truncated "Ticket Planter").
    assert inventory.InventoryMixin._bottomJumpStuckNearTop([_box("Ticket")], "up") is False
    assert inventory.InventoryMixin._bottomJumpStuckNearTop([_box("Gumdrops x50")], "up") is True

    pages = [
        ["Soft Wax x10"],
        ["Ticket"],  # bottom page whose only recognized OCR title is truncated "Ticket"
    ]
    host_txt = _make_inventory_host(monkeypatch, pages)
    assert host_txt._findItemInInventoryByText("Soft Wax") is not None
    assert 100 not in host_txt.state.scrolls
    assert [c for c in host_txt.state.scrolls if abs(c) == 2] == [2]

    host_name = _make_inventory_host(monkeypatch, pages)
    found = host_name.findItemByName("Soft Wax")
    assert found is not None and found[0] == "Soft Wax x10"
    assert 100 not in host_name.state.scrolls
    assert [c for c in host_name.state.scrolls if abs(c) == 2] == [2]


@pytest.mark.parametrize("page0_labels", [["Unrecognized Relic x1"], ["Ticket x500"]])
def test_stalled_bottom_jump_without_landing_landmarks_recovers_all_search_paths(monkeypatch, page0_labels):
    # When page 0 has no non-Tier-0 landmarks and the bottom jump stalls at page 0,
    # upward scans never confirm the bottom edge and must fall back to top-down before exiting.
    pages = [page0_labels] + list(FULL_INVENTORY_PAGES[1:])
    template = np.random.default_rng(17).integers(0, 255, (40, 60, 3), np.uint8)

    def _stall_bottom(host):
        orig_scroll = inventory.mouse.scroll

        def ignore_bottom(clicks, pause=False):
            if clicks <= -50:
                host.state.scrolls.append(clicks)
                return
            orig_scroll(clicks, pause)

        monkeypatch.setattr(inventory.mouse, "scroll", ignore_bottom)

    host_txt = _make_inventory_host(monkeypatch, pages)
    _stall_bottom(host_txt)
    assert host_txt._findItemInInventoryByText("plasticplanter") is not None
    assert -2 in host_txt.state.scrolls

    host_name = _make_inventory_host(monkeypatch, pages)
    _stall_bottom(host_name)
    found = host_name.findItemByName("Plastic Planter")
    assert found is not None and found[0] == "Plastic Planter x1"
    assert -2 in host_name.state.scrolls

    host_img = _make_inventory_host(monkeypatch, pages, template=template, template_pages={14: 90})
    _stall_bottom(host_img)
    assert host_img._findItemInInventory("plasticplanter") == (40, 170)
    assert -2 in host_img.state.scrolls
    assert host_img.state.webhooks == []

    # A genuinely missing bottom-half item still scans downward and terminates cleanly after fallback.
    host_missing = _make_inventory_host(monkeypatch, pages)
    _stall_bottom(host_missing)
    assert host_missing._findItemInInventoryByText("blueclayplanter") is None
    assert -2 in host_missing.state.scrolls


