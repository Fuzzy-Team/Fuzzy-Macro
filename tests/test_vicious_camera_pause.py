"""Replay the shipped Pepper camera turns with fake input sinks and a deterministic clock."""
import ast
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    'src/modules/controls/sleep.py', 'src/modules/screen/virtual_display.py',
    'src/modules/controls/mouse.py', 'src/modules/macro/vicious.py',
    'src/modules/macro/navigation.py', 'paths/vic/travel/pepper_to_mountain_top.py',
    'src/modules/screen/windows_scale.py',
)
RUNNING, PAUSED, STOPPED = 2, 6, 0


def load(name, relative):
    spec = spec_from_file_location(name, ROOT / relative)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def functions(relative, names, **env):
    # Avoid importing the macro and desktop dependencies just to call these functions.
    path = ROOT / relative
    nodes = [node for node in ast.walk(ast.parse(path.read_bytes()))
             if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in nodes} == set(names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), env)
    return SimpleNamespace(**env)


def replay(changes=(), *, windows=True, virtual=False, stalled=False, scale=1.0):
    events = []
    now, started, held = 0.0, None, False
    stalled_status = False
    run = SimpleNamespace(value=RUNNING)
    clock = SimpleNamespace(time=lambda: 100 + now, monotonic=lambda: now)

    def record(kind, *args):
        events.append((kind, args, round(now - started, 3) if started is not None else None, run.value))

    def advance(duration):
        nonlocal now
        now += duration
        if virtual and not stalled_status:
            status()
        if started is None:
            return
        if now > started + 2:
            raise AssertionError(f'camera sequence did not finish: {events!r}')
        for offset, state in changes:
            if round(now - started, 6) >= offset:
                run.value = state

    clock.sleep = advance
    with tempfile.TemporaryDirectory() as directory:
        session = Path(directory)

        def status(age=0):
            (session / 'status.json').write_text(json.dumps(dict(
                protocol=1, updated=clock.time() - age, window_ready=True,
                content=(2000, 100, 1920, 1080))), encoding='utf-8')

        def down(button):
            nonlocal started, held, stalled_status
            assert not held and button == 'right'
            if started is None:
                started = now
                if stalled:
                    stalled_status = True
                    status(5)
            held = True
            record('down')

        def up(button):
            nonlocal held, stalled_status
            assert held and button == 'right'
            held = False
            record('up')
            if stalled_status:
                stalled_status = False
                status()

        def motion(dx, dy):
            assert held, 'drag before right-button press'
            record('drag', dx, dy)

        def win_event(flags, dx, dy, data, extra):
            assert (flags, data, extra) == (1, 0, 0)
            if (dx, dy) in ((1, 0), (-1, 0)):
                assert not held  # The Windows cursor-position report is not a camera drag.
            else:
                motion(dx, dy)

        pag = SimpleNamespace()
        pag.position = lambda: pag.cursor

        def move(x, y, delay):
            pag.cursor = (x, y)
            advance(delay)
            record('move', x, y)

        pag.moveTo = move
        quartz = SimpleNamespace(
            CGEventCreateMouseEvent=lambda _source, kind, point, button: {},
            CGEventSetIntegerValueField=lambda event, key, value: event.update({key: value}),
            CGEventPost=lambda _tap, event: motion(event['dx'], event['dy']),
            kCGMouseButtonRight=1, kCGEventRightMouseDragged=7, kCGHIDEventTap=0,
            kCGMouseEventDeltaX='dx', kCGMouseEventDeltaY='dy',
        )
        pause = load('vicious_camera_sleep', FILES[0])
        pause.time = clock
        pause.set_run_state(run)
        with patch.dict(sys.modules, {'modules.controls.sleep': pause, 'pyautogui': pag}):
            display = load('vicious_camera_display', FILES[1])
        display.POINTER = str(session / 'no-adopted-session')
        display.time = clock
        view = load('vicious_camera_scale', FILES[6])
        view.sys = SimpleNamespace(platform='win32' if windows else 'darwin')
        bounds = view._setView((0, 0, 1920, 1080), scale)
        mouse = functions(FILES[2], ('_toGlobal', 'moveTo', 'reportMove', 'rightDragBy'),
                          windows_scale=view,
                          virtual_display=display, IS_WINDOWS=windows, time=clock, pag=pag,
                          robloxWindowGone=lambda: False,
                          ctypes=SimpleNamespace(windll=SimpleNamespace(user32=SimpleNamespace(mouse_event=win_event))),
                          MOUSEEVENTF_MOVE=1, Quartz=quartz, Button=SimpleNamespace(right='right'),
                          pynputMouse=SimpleNamespace(press=down, release=up))
        turn = functions(FILES[3], ('viciousRotateCamera',), mouse=mouse, raw_time=clock,
                         check_run_state=pause.check_run_state, is_paused=pause.is_paused,
                         wait_while_paused=pause.wait_while_paused).viciousRotateCamera
        def sleep(seconds):
            return pause.sleep(seconds, get_now=clock.monotonic)

        nav = functions(FILES[4], ('runPath',), os=SimpleNamespace(path=os.path),
                        sys=SimpleNamespace(platform='win32' if windows else 'darwin'), sleep=sleep)

        def noop(*args):
            pass

        macro = type('Macro', (), {'viciousRotateCamera': turn})()
        macro.robloxWindow = SimpleNamespace(mx=bounds[0], my=bounds[1], mw=bounds[2], mh=bounds[3])
        macro.setdat = dict(movespeed=29, vicious_camera_sensitivity=1, vicious_key_delay_ms=20)
        macro.keyboard = SimpleNamespace(press=noop, keyDown=noop, keyUp=noop)
        macro.viciousWalk = macro.viciousJump = macro.viciousActivateGlider = noop
        macro.enableShiftLock = macro.disableShiftLock = noop
        macro.viciousRecoverCannon = lambda: True
        if virtual:
            (session / 'size').write_text('1920x1080', encoding='utf-8')
            status()
        previous = Path.cwd()
        try:
            os.chdir(ROOT / 'src')
            with patch.dict(os.environ, {display.ENV: directory if virtual else ''}), \
                 patch.dict(sys.modules, {'pyautogui': pag}):
                result = nav.runPath(macro, 'vic/travel/pepper_to_mountain_top')
        finally:
            os.chdir(previous)
    assert result is True and not held
    return events


def drags(events):
    return [(delta, state) for kind, delta, _, state in events if kind == 'drag']


class TestViciousCameraPause(unittest.TestCase):
    def trace(self, *args, **kwargs):
        events = replay(*args, **kwargs)
        print(f'{self._testMethodName}: {events!r}', flush=True)
        return events

    def test_running_turns_down_then_left(self):
        self.assertEqual(drags(self.trace()), [((0, -25), RUNNING), ((-40, 0), RUNNING)])

    def test_scale_changes_the_view_but_not_the_physical_center_or_turns(self):
        for scale in (1.25, 1.5, 2):
            with self.subTest(scale=scale):
                events = self.trace(scale=scale)
                moves = [point for kind, point, _, _ in events if kind == 'move']
                self.assertEqual(moves, [(960, 540), (960, 540)])
                self.assertEqual(drags(events), [((0, -25), RUNNING), ((-40, 0), RUNNING)])

    def test_windows_pause_retries_the_first_turn_on_resume(self):
        events = self.trace(((0.05, PAUSED), (0.30, RUNNING)))
        self.assertEqual(drags(events), [((0, -25), RUNNING), ((-40, 0), RUNNING)])
        self.assertLessEqual(next(t for kind, _, t, _ in events if kind == 'up'), 0.20)

    def test_resume_before_the_old_release_deadline_still_retries(self):
        events = self.trace(((0.05, PAUSED), (0.15, RUNNING)))
        self.assertEqual(drags(events), [((0, -25), RUNNING), ((-40, 0), RUNNING)])

    def test_mac_without_virtual_display_uses_the_same_pause_rule(self):
        events = self.trace(((0.05, PAUSED), (0.30, RUNNING)), windows=False)
        self.assertEqual(drags(events), [((0, -25), RUNNING), ((-40, 0), RUNNING)])

    def test_stop_during_the_first_turn_sends_no_drag(self):
        events = self.trace(((0.05, STOPPED),))
        self.assertEqual([kind for kind, _, _, _ in events], ['move', 'down', 'up'])

    def test_stop_after_pause_releases_without_waiting_for_resume(self):
        events = self.trace(((0.05, PAUSED), (0.30, STOPPED)))
        self.assertEqual([kind for kind, _, _, _ in events], ['move', 'down', 'up'])
        self.assertLessEqual(events[-1][2], 0.20)

    def test_virtual_pause_still_retries_on_resume(self):
        events = self.trace(((0.05, PAUSED), (0.30, RUNNING)), windows=False, virtual=True)
        self.assertEqual(drags(events), [((0, -25), RUNNING), ((-40, 0), RUNNING)])
        self.assertEqual(next(t for kind, _, t, _ in events if kind == 'up'), 0.20)

    def test_virtual_drag_does_not_wait_for_stale_status(self):
        events = self.trace(windows=False, virtual=True, stalled=True)
        self.assertEqual(drags(events), [((-40, 0), RUNNING)])
        self.assertLessEqual(next(t for kind, _, t, _ in events if kind == 'up'), 0.20)

    def test_non_virtual_gate_does_not_change_other_input_kinds(self):
        pause = load('vicious_gate_sleep', FILES[0])
        pause.set_run_state(SimpleNamespace(value=PAUSED))
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(sys.modules, {'modules.controls.sleep': pause}):
            display = load('vicious_gate_display', FILES[1])
            display.POINTER = str(Path(directory) / 'no-adopted-session')
            with patch.dict(os.environ, {display.ENV: ''}):
                self.assertTrue(all(display.input_allowed(kind) for kind in ('key', 'move', 'pointer', 'cleanup')))


if __name__ == '__main__':
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_dir():
        ROOT = Path(sys.argv.pop(1)).resolve()
    for name in FILES:
        print(f'{sha256((ROOT / name).read_bytes()).hexdigest()}  {name}', flush=True)
    unittest.main(verbosity=2)
