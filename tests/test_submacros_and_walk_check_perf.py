"""Unit tests for PR 4 performance optimizations (submacros, walk_check, quests, badges)."""
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image
import pytest

from modules.macro import badges, quests
from modules.submacros import autoGiftedBasicBee, memoryMatch, ssaRoller, walk_check


# ------------------------------ SSA Roller ----------------------------------


class _FakeClock:
    def __init__(self, start=100.0):
        self.now = start
        self.waits = []

    def time(self):
        return self.now

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += max(0.0, seconds)


def _make_ssa_runner(monkeypatch, clock, double_passive, prompt_sequence, roll_sequence):
    runner = ssaRoller.SsaRollerRunner()
    monkeypatch.setattr(ssaRoller.appManager, "isAppOpen", lambda name: True)
    monkeypatch.setattr(ssaRoller.appManager, "openApp", lambda name: None)
    monkeypatch.setattr(ssaRoller.appManager, "isAppFocused", lambda name: True)
    monkeypatch.setattr(ssaRoller.time, "sleep", lambda s: None)
    monkeypatch.setattr(ssaRoller.time, "time", clock.time)

    class _FakeWindow:
        mx, my, mw, mh, yOffset = 0, 0, 1920, 1080, 0

        def setRobloxWindowBounds(self):
            pass

    monkeypatch.setattr(ssaRoller, "RobloxWindowBounds", _FakeWindow)

    presses = []
    monkeypatch.setattr(ssaRoller.keys, "press", lambda key: presses.append((key, clock.now)))

    prompts = iter(prompt_sequence)
    prompt_calls = []

    def fake_prompt_visible():
        val = next(prompts, False)
        prompt_calls.append(val)
        return val

    clicks = []

    def fake_click_roll(dp):
        clicks.append((dp, clock.now))
        return True

    rolls = iter(roll_sequence)

    def fake_await_roll(cfg, previous):
        clock.now += 0.2
        return next(rolls)

    runner._wait = clock.wait
    runner._prompt_visible = fake_prompt_visible
    runner._open_prompt = lambda: None
    runner._click_roll = fake_click_roll
    runner._look = lambda dp: (False, True, None)
    runner._await_roll = fake_await_roll
    runner._save_roll_image = lambda n: "roll.png"
    runner._emit = lambda *args, **kwargs: None

    config = ssaRoller.normalize_config({
        "main_passive": "pop",
        "double_passive": double_passive,
        "side_passives": [],
        "stats": [],
        "honey_limit": 0,
        "safety": True,
        "wait_for_command": False,
        "manual_review": False,
    })
    return runner, config, presses, clicks, prompt_calls


def test_ssa_single_passive_skips_duplicate_prompt_wait_and_settle(monkeypatch):
    clock = _FakeClock(start=100.0)
    roll1 = (("key1",), {"passives": {"saw"}, "stats": {}, "text": "Saw Star"})
    roll2 = (("key2",), {"passives": {"pop"}, "stats": {}, "text": "Pop Star"})
    # For each single-passive roll:
    # 1) `if double or self._prompt_visible():` -> False
    # 2) `if self._prompt_visible():` after SETTLE_AFTER_ROLL -> False
    # Must NOT call `_prompt_visible()` a 3rd time or sleep SETTLE_AFTER_ROLL again.
    runner, config, presses, clicks, prompt_calls = _make_ssa_runner(
        monkeypatch, clock, double_passive=False,
        prompt_sequence=[False, False, False, False],
        roll_sequence=[roll1, roll2],
    )
    runner._run(config)
    status = runner.get_status()
    assert status["result"] == "success"
    assert status["rolls"] == 2
    assert len(presses) == 2
    assert clicks == []
    # Exactly 2 prompt_visible checks per roll (4 total for 2 rolls), not 3 per roll
    assert len(prompt_calls) == 4
    # Exactly one SETTLE_AFTER_ROLL wait per roll (2 total), not 4
    settle_waits = [w for w in clock.waits if w == pytest.approx(ssaRoller.SETTLE_AFTER_ROLL)]
    assert len(settle_waits) == 2
    # Second roll's interval wait must account for SETTLE_AFTER_ROLL (0.75) + await_roll (0.2) = 0.95s
    # already elapsed since `e` was pressed, so it waits ~0.25s, not ~1.0s!
    assert clock.waits[2] == pytest.approx(ssaRoller.ROLL_INTERVAL - ssaRoller.SETTLE_AFTER_ROLL - 0.2)


def test_ssa_single_passive_with_guarantee_prompt_still_waits_for_close_and_settles(monkeypatch):
    clock = _FakeClock(start=100.0)
    roll1 = (("key1",), {"passives": {"pop"}, "stats": {}, "text": "Pop Star"})
    # 1) initial `self._prompt_visible()` -> False
    # 2) after `e` + settle, `self._prompt_visible()` -> True (triggers _click_roll(False))
    # 3) while loop `self._prompt_visible()` -> True (waits 0.05), then False
    runner, config, presses, clicks, prompt_calls = _make_ssa_runner(
        monkeypatch, clock, double_passive=False,
        prompt_sequence=[False, True, True, False],
        roll_sequence=[roll1],
    )
    runner._run(config)
    assert runner.get_status()["result"] == "success"
    assert len(presses) == 1
    assert len(clicks) == 1 and clicks[0][0] is False
    assert len(prompt_calls) == 4
    settle_waits = [w for w in clock.waits if w == pytest.approx(ssaRoller.SETTLE_AFTER_ROLL)]
    assert len(settle_waits) == 2


def test_ssa_double_passive_still_waits_for_prompt_close_and_settles(monkeypatch):
    clock = _FakeClock(start=100.0)
    roll1 = (("key1",), {"passives": {"pop", "shower"}, "stats": {}, "text": "Pop Star\nStar Shower"})
    # Double passive: skips initial _prompt_visible() due to `double or ...`,
    # clicks roll, then checks prompt close loop (True -> 0.05 -> False) and settles once.
    runner, config, presses, clicks, prompt_calls = _make_ssa_runner(
        monkeypatch, clock, double_passive=True,
        prompt_sequence=[True, False],
        roll_sequence=[roll1],
    )
    runner._run(config)
    assert runner.get_status()["result"] == "success"
    assert presses == []
    assert len(clicks) == 1 and clicks[0][0] is True
    assert len(prompt_calls) == 2
    settle_waits = [w for w in clock.waits if w == pytest.approx(ssaRoller.SETTLE_AFTER_ROLL)]
    assert len(settle_waits) == 1


# ------------------------------ Memory Match --------------------------------


def test_memory_match_template_score_accepts_gray_and_bgr_equally():
    game = object.__new__(memoryMatch.MemoryMatch)
    rng = np.random.RandomState(42)
    tile_bgr = rng.randint(0, 256, (30, 50, 3), dtype=np.uint8)
    tile_gray = cv2.cvtColor(tile_bgr, cv2.COLOR_BGR2GRAY)
    patch = tile_gray[5:25, 10:30].copy()
    variants = [(20, 20, patch)]

    score_bgr = game._template_score(tile_bgr, variants)
    score_gray = game._template_score(tile_gray, variants)
    assert score_bgr == pytest.approx(score_gray, abs=1e-6)
    assert score_gray > 0.99


def test_memory_match_classify_reward_converts_grayscale_once(monkeypatch):
    game = object.__new__(memoryMatch.MemoryMatch)
    rng = np.random.RandomState(7)
    rgb = rng.randint(0, 256, (30, 50, 3), dtype=np.uint8)
    tile_img = Image.fromarray(rgb)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # 10 templates: 9 noise, 1 exact patch from tile
    game.reward_templates = {
        f"noise_{i}": [(16, 16, rng.randint(0, 256, (16, 16), dtype=np.uint8))]
        for i in range(9)
    }
    game.reward_templates["honey"] = [(20, 20, gray[4:24, 12:32].copy())]

    cvt_calls = []
    real_cvt = memoryMatch.cv2.cvtColor

    def tracked_cvt(src, code):
        cvt_calls.append(code)
        return real_cvt(src, code)

    monkeypatch.setattr(memoryMatch.cv2, "cvtColor", tracked_cvt)
    assert game._classify_reward(tile_img) == "honey"
    assert cvt_calls == [cv2.COLOR_RGB2GRAY]


def test_memory_match_skips_templates_and_classification_when_no_prefs_or_disabled(monkeypatch):
    game = object.__new__(memoryMatch.MemoryMatch)
    game.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1000, mh=1000)
    monkeypatch.setattr(memoryMatch, "time", SimpleNamespace(sleep=lambda s: None, time=lambda: 0.0))
    monkeypatch.setattr(memoryMatch, "is_stopped", lambda: False)
    monkeypatch.setattr(memoryMatch, "wait_while_paused", lambda: False)
    monkeypatch.setattr(memoryMatch, "paused_seconds", lambda: 0.0)

    template_loads = []
    classifications = []
    game._get_reward_templates = lambda mm_type: (template_loads.append(mm_type) or {"honey": []})
    game._classify_reward = lambda img: (classifications.append(img) or "honey")
    game._read_chances = lambda *args: 1
    game._open_tile = lambda x, y, first=None: (True, Image.new("RGB", (50, 30), (10, 20, 30)))
    game._wait_until_face_down = lambda x, y: False
    game._winnings_visible = lambda: True
    game._wait_for_winnings_text = lambda: True
    game._board_confirmed_closed = lambda: True

    assert game.solveMemoryMatch("normal", preferred_rewards=[], disabled_rewards=[]) is True
    assert template_loads == []
    assert classifications == []

    # When a preferred reward IS specified, templates load and classification runs
    assert game.solveMemoryMatch("normal", preferred_rewards=["honey"], disabled_rewards=[]) is True
    assert template_loads == ["normal"]
    assert len(classifications) == 2


# ------------------------- Auto Gifted Basic Bee ----------------------------


def _inspect_with_text(monkeypatch, raw_text, star_match=False):
    import modules.screen.ocr as ocr_mod

    runner = object.__new__(autoGiftedBasicBee.AutoGiftedBasicBeeRunner)
    runner._roblox_window = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, yOffset=0)
    runner._templates = {"gifted_star_cv2": "fake_tpl"}

    template_calls = []
    fuzzy_calls = []

    real_fuzzy = autoGiftedBasicBee.AutoGiftedBasicBeeRunner._contains_fuzzy_token

    def tracked_fuzzy(tokens, target, threshold):
        fuzzy_calls.append(target)
        return real_fuzzy(runner, tokens, target, threshold)

    def tracked_match(image, tpl, threshold):
        template_calls.append(threshold)
        return star_match

    runner._contains_fuzzy_token = tracked_fuzzy
    runner._match_template_on_image = tracked_match
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshot", lambda *args: Image.new("RGB", (10, 10)))
    monkeypatch.setattr(ocr_mod, "ocrRead", lambda img: [(None, (raw_text, 1.0))])

    result = runner._inspect_roll_result()
    return result, template_calls, fuzzy_calls


def test_auto_gifted_basic_bee_short_circuits_expensive_checks(monkeypatch):
    # 1) No "gifted" word -> neither KNOWN_BEE_NAMES nor gifted_star template runs
    res, tpl_calls, fuzzy_calls = _inspect_with_text(monkeypatch, "Basic Bee", star_match=True)
    assert res["is_gifted"] is False
    assert tpl_calls == []
    assert not any(name in fuzzy_calls for name in autoGiftedBasicBee.AutoGiftedBasicBeeRunner.KNOWN_BEE_NAMES)

    # 2) Both "gifted" and "bee" -> neither KNOWN_BEE_NAMES nor gifted_star template runs
    res, tpl_calls, fuzzy_calls = _inspect_with_text(monkeypatch, "Gifted Basic Bee", star_match=False)
    assert res["is_gifted"] is True
    assert res["result_code"] == "success"
    assert tpl_calls == []
    assert not any(name in fuzzy_calls for name in autoGiftedBasicBee.AutoGiftedBasicBeeRunner.KNOWN_BEE_NAMES)

    # 3) "gifted" + known bee name without "bee" -> KNOWN_BEE_NAMES runs, template skipped
    res, tpl_calls, fuzzy_calls = _inspect_with_text(monkeypatch, "Gifted Fuzzy", star_match=False)
    assert res["is_gifted"] is True
    assert tpl_calls == []
    assert "fuzzy" in fuzzy_calls

    # 4) "gifted" without "bee" or known bee name -> falls back to gifted_star template
    res, tpl_calls, fuzzy_calls = _inspect_with_text(monkeypatch, "Gifted Mystery", star_match=True)
    assert res["is_gifted"] is True
    assert len(tpl_calls) == 1

    res, tpl_calls, fuzzy_calls = _inspect_with_text(monkeypatch, "Gifted Mystery", star_match=False)
    assert res["is_gifted"] is False
    assert len(tpl_calls) == 1


# ------------------------------ Walk Check ----------------------------------


def _reference_same_scenery_scores(last, view, dtype=np.float32):
    """Exact original full-frame cv2.blur NCC implementation for numerical comparison."""
    corners = cv2.goodFeaturesToTrack(last, walk_check.MAX_CORNERS, 0.02, 8, blockSize=5)
    if corners is None or len(corners) < walk_check.MIN_CORNERS:
        return None, False
    a, b = last.astype(dtype), view.astype(dtype)
    meanA, meanB = cv2.blur(a, walk_check.PATCH), cv2.blur(b, walk_check.PATCH)
    together = cv2.blur(a * b, walk_check.PATCH) - meanA * meanB
    spread = (cv2.blur(a * a, walk_check.PATCH) - meanA * meanA) * (cv2.blur(b * b, walk_check.PATCH) - meanB * meanB)
    alike = together / np.sqrt(np.maximum(spread, 1e-3))
    x, y = corners[:, 0].astype(int).T
    scores = alike[y, x]
    return scores, float((scores > walk_check.SAME_PATCH).mean()) >= walk_check.STILL_SHARE


def test_walk_check_patch_ncc_matches_full_frame_blur_mathematically():
    rng = np.random.RandomState(123)
    base = cv2.resize(rng.randint(0, 256, (56, 80), np.uint8), walk_check.VIEW_SIZE, interpolation=cv2.INTER_CUBIC)
    # Include corners right near all four borders as well as interior
    base[:12, :12] = rng.randint(0, 256, (12, 12), np.uint8)
    base[-12:, -12:] = rng.randint(0, 256, (12, 12), np.uint8)

    # Different test pairs: identical, darkened, noisy, shifted, partially occluded, flat wall
    noisy = np.clip(base.astype(np.int16) + rng.randint(-15, 16, base.shape), 0, 255).astype(np.uint8)
    dark = (base // 2).astype(np.uint8)
    shifted = np.roll(base, 40, axis=1)
    occluded = base.copy()
    occluded[:, :360] = 200
    wall = np.full_like(base, 90)

    for last, view in [
        (base, base),
        (base, noisy),
        (base, dark),
        (base, shifted),
        (base, occluded),
        (wall, wall + 1),
    ]:
        ref_scores_f32, ref_same = _reference_same_scenery_scores(last, view, np.float32)
        ref_scores_f64, _ = _reference_same_scenery_scores(last, view, np.float64)
        assert walk_check._sameScenery(last, view) is ref_same
        if ref_scores_f64 is not None:
            # Verify per-corner NCC values directly against exact full-frame cv2.blur (float64)
            # and threshold decisions against original float32 cv2.blur
            corners = walk_check._findCorners(last)
            kw, kh = walk_check.PATCH
            rx, ry = kw // 2, kh // 2
            padA = cv2.copyMakeBorder(last, ry, ry, rx, rx, cv2.BORDER_REFLECT_101)
            padB = cv2.copyMakeBorder(view, ry, ry, rx, rx, cv2.BORDER_REFLECT_101)
            h, w = last.shape[:2]
            winA = np.lib.stride_tricks.as_strided(
                padA, shape=(h, w, kh, kw), strides=(padA.strides[0], padA.strides[1], padA.strides[0], padA.strides[1])
            )
            winB = np.lib.stride_tricks.as_strided(
                padB, shape=(h, w, kh, kw), strides=(padB.strides[0], padB.strides[1], padB.strides[0], padB.strides[1])
            )
            x, y = corners.T
            pa = winA[y, x].reshape(len(x), -1).astype(np.float32)
            pb = winB[y, x].reshape(len(x), -1).astype(np.float32)
            da = pa - pa.mean(axis=1, keepdims=True)
            db = pb - pb.mean(axis=1, keepdims=True)
            patch_scores = (da * db).mean(axis=1) / np.sqrt(np.maximum((da * da).mean(axis=1) * (db * db).mean(axis=1), 1e-3))
            assert np.allclose(patch_scores, ref_scores_f64, atol=1e-4, rtol=1e-4)
            assert np.array_equal(patch_scores > walk_check.SAME_PATCH, ref_scores_f32 > walk_check.SAME_PATCH)
            # Also verify precomputed corners in both (N, 2) and (N, 1, 2) forms
            assert walk_check._sameScenery(last, view, corners=corners) is ref_same
            assert walk_check._sameScenery(last, view, corners=corners[:, None, :]) is ref_same


def test_walk_check_caches_corners_on_unchanged_stood_at_frame(monkeypatch, tmp_path):
    from modules.controls import keyboard as keyboardModule
    from modules.misc import settingsManager

    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(walk_check, "is_paused", lambda: False)
    monkeypatch.setattr(keyboardModule, "_held", [keyboardModule._Hold("w")])

    base = cv2.resize(np.random.RandomState(1).randint(0, 256, (56, 80), np.uint8),
                      walk_check.VIEW_SIZE, interpolation=cv2.INTER_CUBIC)
    still1 = base.copy()
    still2 = base.copy()
    still2[0, 0] ^= 50
    # 5 distinct jump frames
    jumps = [np.roll(base, 50 + 30 * i, axis=1) for i in range(5)]

    corner_calls = []
    real_gftt = walk_check.cv2.goodFeaturesToTrack

    def tracked_gftt(img, *args, **kwargs):
        corner_calls.append(id(img))
        return real_gftt(img, *args, **kwargs)

    monkeypatch.setattr(walk_check.cv2, "goodFeaturesToTrack", tracked_gftt)

    frames = iter([still1, still2] + jumps)
    check = walk_check.WalkCheck("field_to_hive/rose", None, look=lambda: next(frames))
    check._owner = __import__("threading").get_ident()
    check.begin(88)
    for i in range(7):
        check.look(i * 0.25)

    # still2 became self._stoodAt[0] on tick 1. Across all 5 jump ticks:
    # - still2's corners must be computed ONLY ONCE (not once per jump tick and not twice when stoodAt[0] is last!)
    assert corner_calls.count(id(still2)) == 1


def test_walk_check_grab_converts_grayscale_before_resize(monkeypatch, tmp_path):
    from modules.misc import settingsManager

    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    bgra = np.random.RandomState(9).randint(0, 256, (648, 960, 4), dtype=np.uint8)
    monkeypatch.setattr(walk_check.screenshot, "mssScreenshotNP", lambda *args: bgra)

    resize_inputs = []
    real_resize = walk_check.cv2.resize

    def tracked_resize(src, dsize, *args, **kwargs):
        resize_inputs.append(src.ndim)
        return real_resize(src, dsize, *args, **kwargs)

    monkeypatch.setattr(walk_check.cv2, "resize", tracked_resize)
    window = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080)
    check = walk_check.WalkCheck("field_to_hive/rose", window)
    out = check._grab()
    assert resize_inputs == [2]  # resized 2D grayscale, not 3D BGRA
    assert out.shape == (walk_check.VIEW_SIZE[1], walk_check.VIEW_SIZE[0])


def test_walk_check_same_scenery_rejects_mismatched_shapes_and_handles_non_contiguous():
    rng = np.random.RandomState(11)
    big = rng.randint(0, 256, (333, 480), dtype=np.uint8)
    small = rng.randint(0, 256, (200, 200), dtype=np.uint8)
    with pytest.raises(ValueError):
        walk_check._sameScenery(big, small)

    # Non-contiguous slices and explicit border corners must work safely without OOB reads.
    view_a = big[::2, ::2]
    view_b = view_a.copy()
    h, w = view_a.shape
    border_corners = np.array(
        [[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]]
        + [[x, y] for x in range(10, 50, 10) for y in range(10, 50, 10)],
        dtype=int,
    )
    assert walk_check._sameScenery(view_a, view_b, corners=border_corners) is True


# -------------------------------- Quests ------------------------------------


def test_quests_template_loading_is_lazy_and_cached(monkeypatch, tmp_path):
    monkeypatch.setattr(quests, "_QUEST_GIVER_TEMPLATE_CACHE", {})
    quest_dir = tmp_path / "images" / "quest"
    quest_dir.mkdir(parents=True)
    Image.new("RGBA", (80, 20), (255, 255, 255, 255)).save(quest_dir / "black bear-built-in.png")
    Image.new("RGBA", (160, 40), (255, 255, 255, 255)).save(quest_dir / "black bear-retina.png")
    monkeypatch.chdir(tmp_path)

    open_calls = []
    real_open = quests.Image.open

    def tracked_open(path, *args, **kwargs):
        open_calls.append(str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(quests.Image, "open", tracked_open)

    # First call loads & builds templates and populates cache
    first = quests._getQuestGiverTemplates("black bear", "built-in", isWin32=False)
    assert len(first) == 8  # 7 primary scales + 1 retina fallback (0.7)
    assert len(open_calls) == 2

    # Second call hits cache with zero Image.open calls
    second = quests._getQuestGiverTemplates("black bear", "built-in", isWin32=False)
    assert second is first
    assert len(open_calls) == 2

    # Different key loads separately
    third = quests._getQuestGiverTemplates("black bear", "retina", isWin32=False)
    assert third is not first
    assert len(open_calls) == 4

    # Different working directory with its own ./images/quest does not get stale cache entries
    other_root = tmp_path / "other"
    other_dir = other_root / "images" / "quest"
    other_dir.mkdir(parents=True)
    Image.new("RGBA", (60, 15), (128, 128, 128, 255)).save(other_dir / "black bear-built-in.png")
    monkeypatch.chdir(other_root)
    fourth = quests._getQuestGiverTemplates("black bear", "built-in", isWin32=False)
    assert fourth is not first
    assert len(fourth) == 7  # primary only (no retina file in other_dir)
    assert len(open_calls) == 6  # tried built-in + missing retina fallback


def test_quests_read_quest_card_skips_templates_when_ocr_matches(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)

    template_calls = []
    monkeypatch.setattr(quests, "_getQuestGiverTemplates", lambda *args, **kwargs: template_calls.append(args) or [])

    # Build a minimal Brown Bear quest card screenshot with title bar, 2 complete panels
    # (including dark text blocks inside so readChunks=True would trigger extra contour OCR if called),
    # and a trailing title bar to mark section end.
    title_bar = (229, 240, 247, 255)
    card = (150, 195, 222, 255)
    green = (90, 200, 90, 255)
    log = np.zeros((220, 300, 4), np.uint8)
    log[:] = card
    log[0:34] = title_bar
    log[40:85, 5:295] = green
    log[50:75, 20:260] = (10, 10, 10, 255)
    log[95:140, 5:295] = green
    log[105:130, 20:260] = (10, 10, 10, 255)
    log[160:194] = title_bar
    screen = Image.fromarray(log)

    ocr_calls = []
    row_texts = iter([
        "Collect 5 Red Pollen. Complete!",
        "Collect 5 pollen from the Cactus Field. Complete!",
    ])

    def fake_ocr(image, *, bgr=False):
        ocr_calls.append((bgr, image.size))
        box = [[40, 8], [260, 8], [260, 24], [40, 24]]
        if not bgr:
            return [(box, ("Brown Bear: Red-Cact", 0.9))]
        return [(box, (next(row_texts, "Extra"), 0.9))]

    monkeypatch.setattr(quests.ocr, "ocrRead", fake_ocr)
    monkeypatch.setattr(quests.settingsManager, "saveSettingFile", lambda *args: None)
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, multi=1, isRetina=False, display_type="built-in")
    macro.convertCyrillic = lambda text: text
    macro.questMenuOpen, macro.questMenuStep, macro.questGiverSteps = False, None, {}
    macro.questItemUses = {}
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    macro.parseQuestObjective = lambda text: None
    macro.mapObjectiveToMacroAction = lambda parsed, text: []
    macro.getTiming = lambda key: 0
    macro.saveTiming = lambda key: None

    macro.findQuest("brown bear", questScreens=[screen], logDetection=False)
    # OCR found the title immediately, so templates were NEVER loaded!
    assert template_calls == []
    # Exactly 2 bgr panel OCR calls (one per green panel), NOT 4 (which would happen if readChunks=True also ran!)
    bgr_calls = [c for c in ocr_calls if c[0] is True]
    assert len(bgr_calls) == 2
    statuses = {row["action"]: row["status"] for row in macro.questObservations["brown bear"]}
    assert statuses == {"pollen_red": "complete", "gather_cactus": "complete"}


def test_quests_brown_bear_fallback_still_reads_chunks_when_no_panels(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)

    # A Brown Bear screen with dark text contour on plain card background (no colored objective panels)
    # and a trailing title bar so questEnded is True.
    title_bar = (229, 240, 247, 255)
    card = (150, 195, 222, 255)
    log = np.zeros((200, 300, 4), np.uint8)
    log[:] = card
    log[0:34] = title_bar
    # Dark text block whose bounding box has area between 4000 and 40000 and height <= 75
    log[50:90, 20:260] = (10, 10, 10, 255)
    log[140:174] = title_bar
    screen = Image.fromarray(log)

    bgr_calls = []

    def fake_ocr(image, *, bgr=False):
        box = [[40, 8], [260, 8], [260, 24], [40, 24]]
        if not bgr:
            return [(box, ("Brown Bear: Red-Cact", 0.9))]
        bgr_calls.append(image.size)
        return [(box, ("Collect 5 Red Pollen. Complete!", 0.9))]

    monkeypatch.setattr(quests.ocr, "ocrRead", fake_ocr)
    monkeypatch.setattr(quests.settingsManager, "saveSettingFile", lambda *args: None)
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, multi=1, isRetina=False, display_type="built-in")
    macro.convertCyrillic = lambda text: text
    macro.questMenuOpen, macro.questMenuStep, macro.questGiverSteps = False, None, {}
    macro.questItemUses = {}
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    macro.parseQuestObjective = lambda text: None
    macro.mapObjectiveToMacroAction = lambda parsed, text: []
    macro.getTiming = lambda key: 0
    macro.saveTiming = lambda key: None

    macro.findQuest("brown bear", questScreens=[screen], logDetection=False)
    assert len(bgr_calls) == 1
    statuses = {row["action"]: row["status"] for row in macro.questObservations["brown bear"]}
    assert statuses["pollen_red"] == "complete"


# -------------------------------- Badges ------------------------------------


def test_badges_find_badge_reuses_title_ocr_without_second_ocr_call(monkeypatch):
    def _box(x, y, text, width=60, height=14):
        return [(x, y), (x + width, y), (x + width, y + height), (x, y + height)], (text, 1.0)

    rows = [
        _box(89, 149, "Rose"),
        _box(141, 151, "Grandmaster"),
        _box(89, 170, "Badge Bonus: Red Field Capacity"),
        _box(95, 221, "Complete! (Total: 66,036,003,700)", 196),
        _box(87, 365, "Pepper"),
        _box(159, 367, "Master"),
        _box(89, 386, "Badge Bonus: Flame Pollen"),
        _box(110, 435, "Collect", 100),
    ]

    ocr_calls = []
    monkeypatch.setattr(badges.ocr, "visionLevel", "accurate")

    def fake_ocr(image):
        ocr_calls.append(image.size)
        return rows

    monkeypatch.setattr(badges.ocr, "ocrRead", fake_ocr)

    class _Menu(badges.BadgeMixin):
        robloxWindow = SimpleNamespace(multi=1, mx=0, my=0, mh=1059)

        def convertCyrillic(self, text):
            return text

    screen = Image.new("RGBA", (300, 909))
    pepper = _Menu().findBadge("pepper", badgeScreens=[screen], logDetection=False)
    assert (pepper["status"], pepper["tier"], pepper["click_x"], pepper["click_y"]) == ("claimable", "master", 160, 442)
    assert len(ocr_calls) == 1  # single OCR call on full screen, no second OCR on cropped section!

    ocr_calls.clear()
    rose = _Menu().findBadge("rose", badgeScreens=[screen], logDetection=False)
    assert (rose["status"], rose["tier"]) == ("done", "grandmaster")
    assert len(ocr_calls) == 1
