from types import SimpleNamespace

import numpy as np

from modules.macro import screen


def _make_screen_host(multi=1):
    host = screen.ScreenMixin()
    host.run = None
    host.robloxWindow = SimpleNamespace(mx=10, my=20, mw=1000, mh=800, yOffset=0, multi=multi)
    host.adjustImage = lambda *args: np.zeros((10, 10, 3), dtype=np.uint8)
    host.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host._okButton = lambda: None
    return host


def test_clear_blocking_popups_returns_immediately_when_no_button_absent(monkeypatch):
    host = _make_screen_host()
    sleeps = []
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: sleeps.append(seconds))
    host._noButton = lambda: None
    host.clickYes = lambda **kwargs: (_ for _ in ()).throw(AssertionError("clickYes should not run without No button"))
    host.clickNo = lambda **kwargs: (_ for _ in ()).throw(AssertionError("clickNo should not run without No button"))

    host.clearBlockingPopups()
    assert sleeps == []


def test_clear_blocking_popups_reuses_no_position_without_yes_sleep(monkeypatch):
    host = _make_screen_host()
    sleeps = []
    clicked_at = []
    webhooks = []
    no_calls = []

    monkeypatch.setattr(screen.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(screen, "is_stopped", lambda: False)
    monkeypatch.setattr(screen.mouse, "moveTo", lambda x, y: clicked_at.append((x, y)))
    monkeypatch.setattr(screen.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "click", lambda: clicked_at.append("click"))
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h: np.zeros((h, w, 4), np.uint8))
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: (0.95, (40, 40)))

    def fake_no_button():
        no_calls.append(1)
        return (560, 450)

    host._noButton = fake_no_button
    host.logger = SimpleNamespace(webhook=lambda *args, **kwargs: webhooks.append(args))

    host.clearBlockingPopups()

    assert len(no_calls) == 1
    assert 0.4 not in sleeps
    assert clicked_at == [(560, 450), "click"]
    assert len(webhooks) == 1


def test_clear_blocking_popups_skips_click_when_yes_is_missing(monkeypatch):
    host = _make_screen_host()
    host._noButton = lambda: (560, 450)
    host.clickYes = lambda detectOnly=False: False
    host.clickNo = lambda **kwargs: (_ for _ in ()).throw(AssertionError("clickNo should not run without Yes"))

    host.clearBlockingPopups()


def test_clear_blocking_popups_honors_zero_arg_click_no_override():
    host = _make_screen_host()
    events = []
    host._noButton = lambda: (560, 450)
    host.clickYes = lambda detectOnly=False: True
    host.clickNo = lambda: events.append("no") or True
    host.logger = SimpleNamespace(webhook=lambda *args, **kwargs: events.append("log"))

    host.clearBlockingPopups()
    assert events == ["no", "log"]


def test_click_yes_detect_only_skips_sleep(monkeypatch):
    host = _make_screen_host()
    sleeps = []
    captures = []
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(
        screen,
        "mssScreenshotNP",
        lambda x, y, w, h: captures.append((x, y, w, h)) or np.zeros((h, w, 4), np.uint8),
    )
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: (0.95, (50, 50)))

    assert host.clickYes(detectOnly=True) is True
    assert sleeps == []
    assert captures == [(240, 360, 580, 265)]


def test_click_yes_reuses_single_capture_for_question_ocr(monkeypatch):
    host = _make_screen_host(multi=2)
    sleeps = []
    captures = []
    ocr_sizes = []
    moves = []
    clicks = []

    monkeypatch.setattr(screen.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(screen.mouse, "moveTo", lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(screen.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "click", lambda: clicks.append("click"))

    def fake_capture(x, y, w, h):
        captures.append((x, y, w, h))
        return np.zeros((h * 2, w * 2, 4), np.uint8)

    def fake_ocr(image):
        ocr_sizes.append(image.size)
        return [[[[0, 0]], ("Use Glue?", 1.0)]]

    monkeypatch.setattr(screen, "mssScreenshotNP", fake_capture)
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: (0.95, (80, 100)))
    monkeypatch.setattr(screen.ocr, "ocrRead", fake_ocr)

    assert host.clickYes() is True
    assert sleeps[0] == 0.4
    assert len(captures) == 1
    assert captures[0] == (240, 240, 580, 385)
    assert ocr_sizes == [(800, 770)]
    # bestX = 80 // 2 = 40, bestY = 100 // 2 = 50 -> x + 40 = 280, y + 50 = 410
    assert moves == [(280, 410)]
    assert len(clicks) == 2


def test_click_yes_color_fallback_reuses_single_capture_for_question_ocr(monkeypatch):
    host = _make_screen_host(multi=1)
    captures = []
    moves = []
    clicks = []

    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screen.mouse, "moveTo", lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(screen.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "click", lambda: clicks.append("click"))

    def fake_capture(x, y, w, h):
        captures.append((x, y, w, h))
        frame = np.zeros((h, w, 4), np.uint8)
        # Green Yes button on the left side inside the bottom button band (y >= 120)
        frame[180:230, 60:200, :3] = (40, 180, 40)
        return frame

    monkeypatch.setattr(screen, "mssScreenshotNP", fake_capture)
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: None)
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: [[[[0, 0]], ("Use Glitter?", 1.0)]])

    assert host.clickYes(detect=True) is True
    assert len(captures) == 1
    # Button center inside button band (120..385): bx=60..199 -> center 130, by=60..109 -> center 85
    # Window coords: x=240+130=370, y=360+85=445
    assert moves == [(370, 445)]
    assert len(clicks) == 2


def test_click_yes_color_fallback_refuses_quest_hand_in_from_reused_frame(monkeypatch):
    host = _make_screen_host(multi=1)
    captures = []
    clicks = []

    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screen.mouse, "moveTo", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "click", lambda: clicks.append("click"))

    def fake_capture(x, y, w, h):
        captures.append((x, y, w, h))
        frame = np.zeros((h, w, 4), np.uint8)
        frame[180:230, 60:200, :3] = (40, 180, 40)
        return frame

    monkeypatch.setattr(screen, "mssScreenshotNP", fake_capture)
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: None)
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: [[[[0, 0]], ("Mother Bear will take these stickers", 1.0)]])

    assert host.clickYes(detect=True) is None
    assert len(captures) == 1
    assert clicks == []


def test_click_yes_recaptures_button_band_when_full_frame_is_undersized(monkeypatch):
    host = _make_screen_host(multi=2)
    captures = []
    moves = []
    clicks = []

    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screen.mouse, "moveTo", lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(screen.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "click", lambda: clicks.append("click"))

    def fake_capture(x, y, w, h):
        captures.append((x, y, w, h))
        # Simulate a 1x capture when multi=2 (smaller than expected 2x dimensions)
        return np.zeros((h, w, 4), np.uint8)

    monkeypatch.setattr(screen, "mssScreenshotNP", fake_capture)
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: (0.95, (80, 100)))
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: [[[[0, 0]], ("Use Glue?", 1.0)]])

    assert host.clickYes() is True
    # 1st: full 580x385 (undersized for multi=2), 2nd: fallback button 580x265 at y=360, 3rd: _readYesBox 400x385
    assert captures == [(240, 240, 580, 385), (240, 360, 580, 265), (310, 240, 400, 385)]
    assert moves == [(280, 410)]
    assert len(clicks) == 2


def test_read_yes_box_retries_with_fresh_capture_after_blank_first_frame(monkeypatch):
    host = _make_screen_host(multi=1)
    captures = []
    answers = iter([[], [[[[0, 0]], ("Use Glue?", 1.0)]]])

    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        screen,
        "mssScreenshotNP",
        lambda x, y, w, h: captures.append((x, y, w, h)) or np.zeros((h, w, 4), np.uint8),
    )
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: next(answers))

    text = host._readYesBox(screen=np.zeros((385, 400, 4), np.uint8))
    assert text == "use glue?"
    assert len(captures) == 1


def test_is_make_honey_prompt_checks_image_before_ocr():
    host = _make_screen_host()
    ocr_calls = []
    host.isBesideEImage = lambda name: name == "makehoney"
    host.getTextBesideE = lambda: ocr_calls.append(1) or "make honey"

    assert host.isMakeHoneyPrompt(log=True) is True
    assert ocr_calls == []

    host.isBesideEImage = lambda name: False
    assert host.isMakeHoneyPrompt(log=True) is True
    assert ocr_calls == [1]

    host.getTextBesideE = lambda: "claim hive"
    assert host.isMakeHoneyPrompt() is False
