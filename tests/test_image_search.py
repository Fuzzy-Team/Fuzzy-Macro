import cv2
import numpy as np
import pytest

from modules.macro import hive, quests, screen as macroScreen
from modules.misc.imageManipulation import adjustImage
from modules.screen import imageSearch

POPUPS = {"close": 0.7, "mmopen": 0.8, "blenderclose": 0.8, "dialog": 0.8, "keep": 0.8, "no": 0.8, "stickerbookclose": 0.8}
# searched over and over while there is usually no popup
WAITING = {"disconnect": 0.7, "keep": 0.8}


@pytest.fixture
def display(monkeypatch):
    """Set the display type, and list the size of every screen that gets matched against."""
    def use(kind):
        monkeypatch.setattr(imageSearch, "getScreenData", lambda: {"display_type": kind})
        sizes = []
        match = imageSearch.templateMatch
        monkeypatch.setattr(imageSearch, "templateMatch", lambda small, big: sizes.append(big.shape[:2]) or match(small, big))
        return sizes
    return use


def scenery(height=300, width=440):
    rough = np.random.default_rng(5).integers(0, 255, (height // 20, width // 20, 3), np.uint8)
    return cv2.resize(rough, (width, height), interpolation=cv2.INTER_CUBIC)


def altered(template, how):
    if how == "blurred":
        return cv2.GaussianBlur(template, (0, 0), 1.2)
    if how == "dimmed":
        return (template * 0.5).astype(np.uint8)
    if how == "larger":
        return cv2.resize(template, None, fx=1.05, fy=1.05, interpolation=cv2.INTER_AREA)
    if how == "half size":
        return cv2.resize(template, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    return template


@pytest.mark.parametrize("name", {**POPUPS, **WAITING})
@pytest.mark.parametrize("how", ["as drawn", "blurred", "dimmed", "larger", "half size"])
def test_prescreen_finds_the_same_popup(display, name, how):
    display("retina")
    template = adjustImage("./images/menu", name, "retina")
    drawn = altered(template, how)
    for y, x in ((60, 80), (61, 81)):
        frame = scenery()
        frame[y:y + drawn.shape[0], x:x + drawn.shape[1]] = drawn
        threshold = {**POPUPS, **WAITING}[name]
        plain = imageSearch.locateImageInScreen(template, frame, threshold, return_scale=True)
        assert plain, "the full search has to find it for this to mean anything"
        assert imageSearch.locateImageInScreen(template, frame, threshold, return_scale=True, prescreen=True) == plain


@pytest.mark.parametrize("name", {**POPUPS, **WAITING})
def test_half_size_score_stays_high_at_every_pixel_position(name):
    """Thin text halved on an odd pixel can look too different from its template, and the popup would be missed."""
    template = adjustImage("./images/menu", name, "retina")
    for y, x in ((60, 80), (61, 80), (60, 81), (61, 81)):
        frame = scenery()
        frame[y:y + template.shape[0], x:x + template.shape[1]] = template
        assert not imageSearch._halfSizeRulesOut(template, imageSearch._halved(frame), 0.85 + imageSearch._PRESCREEN_MARGIN)


def test_see_through_popup_is_still_found(display):
    """It scores just over the threshold at full size and well under it at half size."""
    display("retina")
    template = adjustImage("./images/menu", "mmopen", "retina")
    frame = scenery()
    area = frame[61:61 + template.shape[0], 81:81 + template.shape[1]]
    area[:] = (template * 0.65 + area * 0.35).astype(np.uint8)
    assert imageSearch.templateMatch(imageSearch._halved(template), imageSearch._halved(frame))[1] < 0.7
    assert imageSearch.locateImageInScreen(template, frame, 0.8, prescreen=True)[1] == (81, 61)


def test_prescreen_skips_the_full_search_of_an_empty_screen(display):
    sizes = display("retina")
    template = adjustImage("./images/menu", "keep", "retina")
    assert imageSearch.locateImageInScreen(template, scenery(), 0.8, prescreen=True) is None
    assert sizes == [(150, 220)] * 9


@pytest.mark.parametrize("kind, threshold, prescreen", [("built-in", 0.8, True), ("retina", 0, True), ("retina", 0.8, False)])
def test_full_search_is_kept_without_detail_a_threshold_or_the_option(display, kind, threshold, prescreen):
    sizes = display(kind)
    template = adjustImage("./images/menu", "keep", kind)
    imageSearch.locateImageInScreen(template, scenery(), threshold, prescreen=prescreen)
    assert sizes and set(sizes) == {(300, 440)}


def test_prescreen_works_on_a_new_screenshot(display, monkeypatch):
    sizes = display("retina")
    monkeypatch.setattr(imageSearch, "captureRegionBGR", lambda *region: scenery())
    template = adjustImage("./images/menu", "keep", "retina")
    assert imageSearch.locateImageOnScreen(template, 0, 0, 220, 150, 0.8, prescreen=True) is None
    assert sizes == [(150, 220)] * 9


def test_small_template_is_searched_at_full_size(display):
    sizes = display("retina")
    template = scenery()[50:68, 60:78]
    assert imageSearch.locateImageInScreen(template, scenery(), 0.8, scales=[1.0], prescreen=True)[1] == (60, 50)
    assert sizes == [(300, 440)]


@pytest.mark.parametrize("screen, channels", [(np.zeros((1, 300, 3), np.uint8), 3), (scenery(), 4)])
def test_prescreen_accepts_what_the_full_search_accepts(display, screen, channels):
    """A one-pixel area can't be halved, and a template with transparency can't be compared with a BGR screen."""
    display("retina")
    template = np.dstack([scenery()[50:100, 60:120]] * 2)[:, :, :channels]
    assert imageSearch.locateImageInScreen(template, screen, 0.8, prescreen=True) is None


def test_reset_prescreens_every_popup_but_not_the_health_bar(monkeypatch):
    """A missed health bar ends the respawn wait early, and its area is small anyway."""
    searches = {}

    class Stop(Exception):
        pass

    def search(target, x, y, w, h, threshold=0, **options):
        searches[target] = options.get("prescreen", False)
        if target == "emptyhealth_new":
            raise Stop
    for module in (hive, quests, macroScreen):
        monkeypatch.setattr(module, "locateImageOnScreen", search)
        monkeypatch.setattr(module, "is_stopped", lambda: False)
        monkeypatch.setattr(module.time, "sleep", lambda seconds: None)

    class Nothing:
        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    class Macro(hive.HiveMixin, macroScreen.ScreenMixin, quests.QuestMixin):
        questMenuOpen = False
        keyboard = logger = Nothing()
        robloxWindow = type("Window", (), {"mx": 0, "my": 0, "mw": 1440, "mh": 900, "multi": 2})()
        adjustImage = set_task_status = clear_task_status = moveMouseToDefault = lambda self, *args, **kwargs: args[-1] if args else None

    with pytest.raises(Stop):
        Macro().reset()
    assert searches == {**dict.fromkeys(POPUPS, True), "emptyhealth_new": False}


def test_keep_old_check_prescreens(monkeypatch):
    searches = []
    monkeypatch.setattr(macroScreen, "locateImageOnScreen", lambda *args, **options: searches.append(options))
    macro = macroScreen.ScreenMixin()
    macro.robloxWindow = type("Window", (), {"mx": 0, "my": 0, "mw": 1440, "mh": 900})()
    macro.adjustImage = lambda path, name: name
    assert macro.keepOldCheck() is None
    assert searches == [{"prescreen": True}]
