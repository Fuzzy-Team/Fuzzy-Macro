"""Linux support that can be checked without a Linux desktop. The modules only touch devices when used."""
import ast
import json
import os
import random
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform == "win32":
    pytest.skip("needs fcntl", allow_module_level=True)

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from modules.bitmap_matcher import portable
from modules.controls import linux_input
from modules.screen import linux_screen, linux_screen_share


# ---- bitmap matcher ----
def _slow_matches(screen, bitmap, x, y, w, h, variance):
    """The matcher's rules written out plainly."""
    screen, bitmap = np.asarray(screen.convert("RGB"), int), np.asarray(bitmap.convert("RGBA"), int)
    mask = bitmap[:, :, 3] > 128
    height, width = mask.shape
    if not mask.any():
        return []
    right = min(screen.shape[1] if w is None else x + w, screen.shape[1] - width + 1)
    bottom = min(screen.shape[0] if h is None else y + h, screen.shape[0] - height + 1)
    return [(left, top) for left in range(max(0, x), right) for top in range(max(0, y), bottom)
            if (abs(screen[top:top + height, left:left + width] - bitmap[:, :, :3]).max(axis=2)[mask] <= variance).all()]


@pytest.mark.parametrize("seed", range(40))
def test_portable_matcher_finds_what_the_rules_say(seed):
    chance = random.Random(seed)
    pixels = np.random.default_rng(seed)
    screen = Image.fromarray(pixels.integers(0, 3, (24, 30, 3), np.uint8) * 5)
    left, top, width, height = chance.randrange(24), chance.randrange(20), chance.randint(1, 4), chance.randint(1, 3)
    bitmap = np.asarray(screen.crop((left, top, left + width, top + height)).convert("RGBA")).copy()
    bitmap[:, :, 3] = pixels.choice([0, 128, 129, 255], bitmap.shape[:2])
    area = chance.choice([(0, 0, None, None), (3, 2, 15, 12), (-2, -1, 20, 18), (28, 22, 9, 9)])
    variance = chance.choice([0, 0, 4, 5, 300])
    expected = _slow_matches(screen, Image.fromarray(bitmap), *area, variance)
    matchers = [portable]
    if sys.platform == "darwin":
        from modules import bitmap_matcher  # the compiled one, which the portable one has to agree with
        matchers.append(bitmap_matcher)
    for matcher in matchers:
        found = matcher.find_all_bitmap_cython(screen, Image.fromarray(bitmap), *area, variance)
        assert [tuple(match) for match in found] == expected
        assert matcher.find_bitmap_cython(screen, Image.fromarray(bitmap), *area, variance) == (expected[0] if expected else None)
        assert len(matcher.find_all_bitmap_cython(screen, Image.fromarray(bitmap), *area, variance, max_matches=2)) == min(2, len(expected))


# ---- shared frames ----
@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_screen, "SLOT_BYTES", 64 * 64 * 4)
    monkeypatch.setattr(linux_screen, "SHARE_BYTES", linux_screen.HEADER_SIZE + 3 * 64 * 64 * 4)
    for name in ("SLOT_BYTES", "SHARE_BYTES"):
        monkeypatch.setattr(linux_screen_share.layout, name, getattr(linux_screen, name))
    monkeypatch.setattr(linux_screen, "is_wayland", lambda: True)
    path = str(tmp_path / "frames")
    writer = linux_screen_share.FrameWriter(path)
    monkeypatch.setenv(linux_screen.SHARE_VARIABLE, path)
    return writer


def _write(writer, frame, padding=0):
    height, width = frame.shape[:2]
    rows = np.zeros((height, width * 4 + padding), np.uint8)
    rows[:, :width * 4] = frame.reshape(height, -1)
    writer.write(rows.tobytes(), width, height, width * 4 + padding)


@pytest.mark.parametrize("padding", [0, 24])
def test_shared_screen_is_read_like_an_mss_session(shared, padding):
    pytest.importorskip("mss")
    for seed in range(5):  # more frames than there are slots
        frame = np.random.default_rng(seed).integers(0, 256, (40, 50, 4), np.uint8)
        frame[:, :, 3] = 255
        _write(shared, frame, padding)
        with linux_screen.ScreenShareSession() as session:
            assert session.monitors[1] == {"left": 0, "top": 0, "width": 50, "height": 40}
            shot = session.grab({"left": 10, "top": 5, "width": 20, "height": 8})
            assert (np.asarray(shot) == frame[5:13, 10:30]).all() and shot.size == (20, 8)
            assert (np.asarray(session.grab((10, 5, 30, 13))) == frame[5:13, 10:30]).all()
            edge = np.asarray(session.grab({"left": 45, "top": -2, "width": 10, "height": 6}))
            assert (edge[2:, :5] == frame[:4, 45:]).all() and not edge[:2, :, :3].any() and not edge[:, 5:, :3].any()


def test_a_share_that_ended_is_an_error_and_a_still_screen_is_not(shared, monkeypatch):
    pytest.importorskip("mss")
    region = {"left": 0, "top": 0, "width": 4, "height": 4}
    session = linux_screen.ScreenShareSession()
    with pytest.raises(linux_screen.ScreenShareError):
        session.grab(region)  # nothing sent yet
    _write(shared, np.full((40, 50, 4), 7, np.uint8))
    now = linux_screen.time.monotonic()
    monkeypatch.setattr(linux_screen.time, "monotonic", lambda: now + 60)
    with pytest.raises(linux_screen.ScreenShareError):
        session.grab(region)
    shared.still_alive()
    assert np.asarray(session.grab(region))[0, 0, 0] == 7


HEADER_WRITER = """
import os, sys, threading
sys.path.insert(0, sys.argv[1])
from modules.screen import linux_screen_share
linux_screen_share.layout.SLOT_BYTES, linux_screen_share.layout.SHARE_BYTES = 64, 256
writer = linux_screen_share.FrameWriter(sys.argv[2])
writer.write(bytes(64), 4, 4, 16)
print("ready", flush=True)
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
while True:
    writer.write(bytes(64), 4, 4, 16)
    writer.still_alive()
"""


def test_a_header_is_never_read_half_written(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_screen, "SHARE_BYTES", 256)
    path = str(tmp_path / "frames")
    source = str(Path(linux_screen.__file__).parents[2])
    # Its own process, because threads take turns and would never meet in the middle of a write
    writer = subprocess.Popen([sys.executable, "-c", HEADER_WRITER, source, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert writer.stdout.readline().strip() == b"ready"
        frames = linux_screen._Frames(path)
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            assert frames.size() == (4, 4)
    finally:
        writer.stdin.close()
        writer.wait(timeout=10)
        writer.stdout.close()


# ---- Sober ----
@pytest.mark.parametrize("link, expected", [
    ("roblox://placeID=1", "roblox://experiences/start?placeId=1"),
    ("roblox://placeID=1&linkCode=23", "roblox://experiences/start?placeId=1&linkCode=23"),
    ("roblox://placeId=1&gameInstanceId=a-b", "roblox://experiences/start?placeId=1&gameInstanceId=a-b"),
    ("roblox://navigation/share_links?code=c&type=Server", "roblox://navigation/share_links?code=c&type=Server"),
])
def test_join_links_take_the_form_sober_opens(link, expected):
    assert linux_screen.sober_link(link) == expected


@pytest.mark.parametrize("sober_open, closes, skipped, expected", [
    (False, True, False, ["open"]),
    (True, True, False, ["close", "open"]),  # Sober refuses a link while it is open
    (True, False, False, ["close"]),
    (True, True, True, ["close"]),  # stopped or skipped while Sober was closing
])
def test_sober_is_closed_before_it_gets_a_join_link(monkeypatch, sober_open, closes, skipped, expected):
    appManager = pytest.importorskip("modules.misc.appManager")
    events = []
    monkeypatch.setattr(appManager, "linux_screen", SimpleNamespace(
        is_roblox_open=lambda: sober_open,
        roblox_app=lambda: "Sober",
        close_roblox=lambda: events.append("close") or closes,
        open_roblox=lambda link: events.append("open"),
    ), raising=False)
    appManager.openDeeplinkLinux("roblox://placeID=1&linkCode=2", cancelled=lambda: skipped and "close" in events)
    assert events == expected


@pytest.mark.parametrize("session, x, expected", [
    ("wayland", object(), ("fuzzy-macro-no-wayland", "x11")),
    ("wayland", None, ("wayland-0", None)),  # no X server to put Sober on
    ("x11", object(), ("wayland-0", None)),
])
def test_sober_opens_where_the_macro_can_see_its_window(monkeypatch, session, x, expected):
    monkeypatch.setenv("XDG_SESSION_TYPE", session)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.delenv("SDL_VIDEODRIVER", raising=False)
    monkeypatch.setattr(linux_screen, "x_display", lambda: x)
    monkeypatch.setattr(linux_screen, "roblox_app", lambda: "Sober")
    started = []
    monkeypatch.setattr(linux_screen.subprocess, "Popen", lambda command, **options: started.append((command, options["env"])))
    linux_screen.open_roblox("roblox://navigation/share_links?code=c&type=Server")
    (command, environment), = started
    assert command == ["flatpak", "run", linux_screen.SOBER, "roblox://navigation/share_links?code=c&type=Server"]
    assert (environment["WAYLAND_DISPLAY"], environment.get("SDL_VIDEODRIVER")) == expected


# ---- Cordial and Nightcap ----
CORDIAL, NIGHTCAP = "io.github.luohoa97.Cordial", "io.github.CoderDayton.nightcap"


def installed(monkeypatch, *names):
    """Flatpaks by their id, other installs by their command."""
    monkeypatch.setattr(linux_screen, "_app", None)
    monkeypatch.setattr(linux_screen, "_has_flatpak", lambda app: app in names)
    monkeypatch.setattr(linux_screen.shutil, "which", lambda name: f"/usr/bin/{name}" if name in names else None)


@pytest.mark.parametrize("names, expected", [
    ([linux_screen.SOBER, CORDIAL, NIGHTCAP], "Sober"),
    ([CORDIAL], "Cordial"),
    (["cordial"], "Cordial"),
    ([NIGHTCAP], "Nightcap"),
    (["mocktail"], "Nightcap"),
    ([], "Sober"),
])
def test_the_installed_app_opens_roblox(monkeypatch, names, expected):
    installed(monkeypatch, *names)
    assert linux_screen.roblox_app() == expected


@pytest.mark.parametrize("name, start", [
    (CORDIAL, ["flatpak", "run", CORDIAL, "--play", "--fullscreen"]),
    ("cordial", ["/usr/bin/cordial", "--play", "--fullscreen"]),
    (NIGHTCAP, ["flatpak", "run", NIGHTCAP, "--play"]),
    ("mocktail", ["/usr/bin/mocktail", "--play"]),
])
def test_the_game_starts_on_x_without_the_apps_launcher(monkeypatch, name, start):
    installed(monkeypatch, name)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(linux_screen, "x_display", lambda: object())
    started = []
    monkeypatch.setattr(linux_screen.subprocess, "Popen", lambda command, **options: started.append((command, options["env"])))
    linux_screen.open_roblox("roblox://placeID=1&linkCode=23")
    (command, environment), = started
    assert command == start + ["roblox://experiences/start?placeId=1&linkCode=23"]
    assert (environment["CORDIAL_X11"], environment["SDL_VIDEODRIVER"]) == ("1", "x11")


def test_the_app_that_was_open_opens_again(monkeypatch):
    installed(monkeypatch, linux_screen.SOBER, CORDIAL, NIGHTCAP)
    monkeypatch.setattr(linux_screen, "_sober_instances", lambda: set())
    monkeypatch.setattr(linux_screen, "_other_games", lambda: {7: "Nightcap"})
    assert linux_screen.roblox_instances() == {"Nightcap 7"}
    monkeypatch.setattr(linux_screen, "_other_games", lambda: {})
    assert not linux_screen.is_roblox_open()
    assert linux_screen.roblox_app() == "Nightcap"


def test_only_the_game_counts_as_roblox(tmp_path):
    for pid, command in {"10": b"/app/bin/cordial-run\0--fullscreen\0", "11": b"/app/bin/cordial-shell\0",
                         "12": b"", "13": b"grep\0cordial-run\0", "self": b"cordial-run\0",
                         "20": b"mocktail\0--play\0", "21": b"/usr/bin/mocktail_settings\0"}.items():
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "cmdline").write_bytes(command)
    (tmp_path / "14").mkdir()  # closed while it was being read
    assert linux_screen._other_games(str(tmp_path)) == {10: "Cordial", 20: "Nightcap"}
    assert linux_screen._other_games(str(tmp_path / "missing")) == {}


@pytest.mark.parametrize("names, expected", [
    (("sober", "org.vinegarhq.Sober"), True),
    (("cordial", "Cordial"), True),
    (("Cordial", "Cordial"), False),
    ((CORDIAL, CORDIAL), False),
    (("mocktail", NIGHTCAP), True),
    (("mocktail_settings", "Mocktail_settings"), False),
    ((NIGHTCAP, NIGHTCAP), False),
    ((), False),
])
def test_a_launcher_is_not_the_game_window(names, expected):
    assert linux_screen._is_game_window(names) is expected


@pytest.mark.parametrize("stops_on, closes", [(signal.SIGTERM, True), (signal.SIGKILL, True), (None, False)])
def test_the_game_is_asked_to_close_before_it_is_forced(monkeypatch, stops_on, closes):
    monkeypatch.setattr(linux_screen, "_app", None)
    games, sent, clock = {7: "Cordial"}, [], [0]

    def kill(pid, number):
        sent.append((pid, number))
        if number == stops_on:
            games.clear()

    monkeypatch.setattr(linux_screen, "_sober_instances", lambda: set())
    monkeypatch.setattr(linux_screen, "_other_games", lambda: dict(games))
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(linux_screen.subprocess, "run", lambda *args, **options: None)
    monkeypatch.setattr(linux_screen, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds)))
    assert linux_screen.close_roblox() is closes
    assert sent == [(7, signal.SIGTERM)] + ([] if stops_on == signal.SIGTERM else [(7, signal.SIGKILL)])


@pytest.mark.parametrize("window, usable", [(None, False), ({"id": 1}, True)])
def test_start_reopens_a_sober_the_macro_cannot_see(monkeypatch, window, usable):
    appManager = pytest.importorskip("modules.misc.appManager")
    monkeypatch.setattr(appManager, "linux_screen", linux_screen, raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(linux_screen, "x_display", lambda: object())
    monkeypatch.setattr(linux_screen, "is_roblox_open", lambda: True)
    monkeypatch.setattr(linux_screen, "roblox_window", lambda: window)
    monkeypatch.setattr(linux_screen, "focus_roblox", lambda: False)
    assert appManager.openAppLinux() is usable


@pytest.mark.parametrize("window, visible", [(None, False), ({"id": 1}, True)])
def test_a_game_window_x_cannot_see_does_not_count_as_visible(monkeypatch, window, visible):
    appManager = pytest.importorskip("modules.misc.appManager")
    monkeypatch.setattr(appManager, "linux_screen", linux_screen, raising=False)
    monkeypatch.setattr(linux_screen, "roblox_window", lambda: window)
    assert appManager.robloxWindowVisibleLinux() is visible


def test_linux_has_every_window_helper_mac_and_windows_have():
    appManager = pytest.importorskip("modules.misc.appManager")
    tree = ast.parse(Path(appManager.__file__).read_text(encoding="utf-8"))
    picks = [node for node in tree.body if isinstance(node, ast.If) and ast.unparse(node.test) == "IS_LINUX"
             and any(isinstance(line, ast.Assign) and line.targets[0].id == "openApp" for line in node.body)]
    assert len(picks) == 1

    def names(lines):
        return {line.targets[0].id for line in lines if isinstance(line, ast.Assign)}

    others = picks[0].orelse[0]
    assert names(others.body) | names(others.orelse) <= names(picks[0].body)


def test_system_programs_do_not_get_the_macros_python_or_certificates(monkeypatch):
    for name in ("SSL_CERT_FILE", "PYTHONPATH", "VIRTUAL_ENV"):
        monkeypatch.setenv(name, "/macro")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    environment = linux_screen.clean_environment()
    assert "/macro" not in environment.values() and environment["WAYLAND_DISPLAY"] == "wayland-0"


# ---- input ----
class FakeDevice:
    def __init__(self, log):
        self.log = log

    def send(self, *events):
        self.log.append((linux_input.time.monotonic(), events))


@pytest.fixture
def sent(monkeypatch):
    log = []
    device = FakeDevice(log)
    monkeypatch.setattr(linux_input._devices, "_made", (device, device, device))
    monkeypatch.setattr(linux_input, "_pressed_at", {})
    monkeypatch.setattr(linux_input, "_last_camera_key", 0.0)
    monkeypatch.setattr(linux_input, "_last_sent", None)
    monkeypatch.setattr(linux_screen, "x_key", lambda char: None)
    return log


def test_every_key_the_macro_and_patterns_name_exists():
    named = "wasdeorzxqtp0123456789,./" + "\\"
    for key in [*named, "space", "enter", "esc", "shift", "pageup", "pagedown", "left", "right", "up", "down", "f11"]:
        assert key in linux_input.KEY_CODES
    # spot checks against linux/input-event-codes.h
    assert [linux_input.KEY_CODES[key][0] for key in ("1", "0", "w", "a", "/", "f1", "f10", "f13", "num0")] == [2, 11, 17, 30, 53, 59, 68, 183, 82]
    assert linux_input.KEY_CODES["?"] == (53, True)


def test_a_tapped_key_is_held_long_enough_for_sober(sent):
    linux_input.key_down("e")
    linux_input.key_up("e")
    (pressed, down), (released, up) = sent
    assert down == ((1, 18, 1),) and up == ((1, 18, 0),)
    assert released - pressed >= linux_input.MIN_KEY_SECONDS


def test_camera_keys_keep_their_distance_and_others_do_not_wait(sent):
    for key in (",", "."):
        linux_input.key_down(key)
    assert sent[1][0] - sent[0][0] >= linux_input.CAMERA_KEY_SECONDS * 0.95
    linux_input.key_down("w")
    assert sent[2][0] - sent[1][0] < 0.05


def test_moving_to_the_same_place_again_still_moves(sent, monkeypatch):
    monkeypatch.setattr(linux_screen, "pointer_space", lambda: (1920, 1080))
    linux_input.move_to(960, 540)
    linux_input.move_to(960, 540)
    assert len(sent) == 3 and sent[0][1] == sent[2][1] != sent[1][1]
    for (_, _, value), size, pixel in zip(sent[0][1], (1920, 1080), (960, 540)):
        assert value * size // linux_input.ABS_RANGE == pixel  # how the desktop turns it back into pixels


def test_typing_follows_the_layout_but_controls_do_not(sent, monkeypatch):
    monkeypatch.setattr(linux_screen, "x_key", lambda char: (2, True) if char == "1" else None)  # as on AZERTY
    linux_input.type_text("1", 0)
    assert [events[0][1:] for _, events in sent] == [(42, 1), (2, 1), (2, 0), (42, 0)]
    sent.clear()
    linux_input.key_down("1")
    assert [events[0][1:] for _, events in sent] == [(2, 1)]


def test_hotkeys_get_the_names_settings_use(monkeypatch):
    from modules.controls.hotkeys import listener_key_name
    monkeypatch.setattr(linux_screen, "x_key_char", lambda code: None)
    events = [(1, 59, 1), (0, 0, 0), (1, 59, 0), (1, 29, 1), (1, 34, 1), (1, 79, 1), (1, 104, 1), (1, 272, 1), (1, 57, 2)]
    names = []
    listener = linux_input.Listener(lambda key: names.append("+" + listener_key_name(key)),
                                          lambda key: names.append("-" + listener_key_name(key)))
    listener._read_events(b"".join(struct.pack("llHHi", 0, 0, *event) for event in events))
    assert names == ["+F1", "-F1", "+Ctrl", "+G", "+Numpad1", "+PageUp", "+Space"]


def test_a_finished_thread_closes_its_x_connection(monkeypatch):
    """mss's own close() can't find the connection by then, and the X server only takes about 250."""
    import threading
    mss_session = pytest.importorskip("modules.screen.mss_session")
    closed = []

    class Session:
        def __init__(self):
            self._handles = threading.local()
            self._handles.display = threading.current_thread().name
            self.xlib = SimpleNamespace(XCloseDisplay=closed.append)

        def close(self):
            raise AssertionError("this puts back the X error handler every other thread needs")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(mss_session, "new_mss", Session)
    monkeypatch.setattr(mss_session, "_local", threading.local())
    for name in ("first", "second"):
        thread = threading.Thread(target=mss_session.get_mss, name=name)
        thread.start()
        thread.join()
    assert closed == ["first", "second"]


# ---- scripts ----
def test_share_helper_reports_missing_libraries(tmp_path):
    """The parent reads this line, so a Python without GStreamer must end cleanly instead of with a traceback."""
    helper = subprocess.Popen([sys.executable, "-S", linux_screen_share.__file__, str(tmp_path / "frames"), str(tmp_path / "token")],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert json.loads(helper.stdout.readline())["reason"] in ("libraries", "portal")
        assert helper.wait(timeout=30) == 1
    finally:
        helper.kill()
        helper.communicate()


# ---- installer ----
@pytest.mark.parametrize("name, keys, readable, expected", [
    ("Keyboard", "1000000000007 fffffffffffffffe", True, True),
    ("Keyboard", "1000000000007 fffffffffffffffe", False, False),
    ("Power Button", "10000000000000 0", False, True),
    ("Fuzzy Macro keyboard", "fffffffe", False, True),
])
def test_installer_checks_the_keyboard_can_be_read(tmp_path, name, keys, readable, expected):
    script = (Path(__file__).parents[1] / "install_dependencies.sh").read_text(encoding="utf-8")
    function = script[script.index("keyboard_readable() {"):script.index("allow_input() {")]
    device = tmp_path / "sys" / "event0" / "device"
    (device / "capabilities").mkdir(parents=True)
    (device / "name").write_text(name + "\n")
    (device / "capabilities" / "key").write_text(keys + "\n")
    (tmp_path / "dev").mkdir()
    if readable:  # a device that is not there cannot be read
        (tmp_path / "dev" / "event0").write_text("")
    function = function.replace("/sys/class/input", str(tmp_path / "sys")).replace("/dev/input", str(tmp_path / "dev"))
    result = subprocess.run(["bash", "-c", function + "keyboard_readable"])
    assert (result.returncode == 0) == expected
