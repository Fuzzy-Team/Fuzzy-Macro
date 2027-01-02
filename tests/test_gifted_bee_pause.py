"""Replay the tool's pause decisions without loading game or native modules."""
import ast
from difflib import SequenceMatcher
import hashlib
from itertools import product
from pathlib import Path
import re
import sys
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "src/modules/submacros/autoGiftedBasicBee.py"
FILTERS = ("gifted_other", "legendary", "mythic")


def noop(*_args):
    pass


def load_runner(source, **boundaries):
    # The class imports OCR lazily; its module-level imports would load native capture/input.
    tree = ast.parse(source.read_bytes(), str(source))
    runner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "AutoGiftedBasicBeeRunner")
    namespace = dict(re=re, SequenceMatcher=SequenceMatcher, **boundaries)
    exec(compile(ast.Module(body=[runner], type_ignores=[]), str(source), "exec"), namespace)
    return namespace[runner.name]


def replay(text, enabled, answer=True, source=SOURCE):
    """text is what the screen shows after the roll, or a list with one entry per roll."""
    texts = [text] if isinstance(text, str) else text
    pending, prompts, items, drags = [], [], [], []
    modules = ModuleType("modules")
    modules.screen = ModuleType("modules.screen")
    ocr = modules.screen.ocr = ModuleType("modules.screen.ocr")
    ocr.ocrRead = lambda image: [(None, (image, 1.0))]

    def dialog(_title, body):
        prompts.append(body)
        return answer

    def thread(*, target, args, daemon):
        return SimpleNamespace(start=lambda: pending.append((target, args)), is_alive=lambda: False)

    runner = load_runner(
        source,
        time=SimpleNamespace(sleep=noop),
        threading=SimpleNamespace(Thread=thread, Event=threading.Event, Lock=threading.Lock),
        mouse=SimpleNamespace(getPos=lambda: (250, 30), moveTo=noop, click=noop, mouseUp=noop),
        mssScreenshot=lambda *_box: texts[len(drags) - 1],
        messageBox=SimpleNamespace(msgBoxOkCancel=dialog),
    )()
    window = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, yOffset=0)
    runner._activate_roblox = lambda: setattr(runner, "_roblox_window", window)
    runner._toggle_inventory = noop
    runner._templates = {"gifted_star_cv2": None}
    runner._match_template_on_image = lambda *_args: False

    def find_item(item):
        items.append(item)
        return {"royaljelly": (40, 180), "basicegg": (40, 220)}[item]

    def confirm():
        if len(drags) == len(texts) + 1:
            runner.stop()
            runner._raise_if_stopped()
        return True

    runner._find_item_in_inventory = find_item
    runner._drag_item_to_bee_slot = lambda item, slot: drags.append((item, slot))
    runner._wait_for_yes_and_click = confirm

    settings = {f"pause_on_{name}": name in enabled for name in (*FILTERS, "gifted_basic")}
    assert runner.start(pause_settings=settings)["ok"]
    (target, args), = pending
    with patch.dict(sys.modules, {"modules": modules, "modules.screen": modules.screen, "modules.screen.ocr": ocr}):
        target(*args)
    return prompts, items, drags, runner.get_status()


class TestGiftedBeePause(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print(f"sha256 {hashlib.sha256(SOURCE.read_bytes()).hexdigest()}  {SOURCE}")

    def assert_roll(self, text, enabled, should_pause, answer=True):
        prompts, items, drags, status = replay(text, enabled, answer)
        should_keep = should_pause and answer is not False
        self.assertEqual(len(prompts), int(should_pause), f"{text}: inventory requests {items}")
        self.assertEqual(items, ["royaljelly"] if should_keep else ["royaljelly", "basicegg"])
        self.assertEqual(len(drags), len(items))
        self.assertEqual(status["result"], "stopped")
        self.assertEqual(status["last_detected_text"], text)
        self.assertEqual((status["royal_jellies_used"], status["basic_eggs_used"], status["rolls"]), (1, 0, 1))

    def test_each_matching_checkbox_can_pause_a_roll(self):
        for text, matching in (
            ("Gifted Fuzzy Bee", {"gifted_other", "mythic"}),
            ("Gifted Music Bee", {"gifted_other", "legendary"}),
            ("Fuzzy Bee", {"mythic"}),
            ("Music Bee", {"legendary"}),
            ("Gifted Hasty Bee", {"gifted_other"}),
            ("Hasty Bee", set()),
            ("Basic Bee", set()),
            ("Gifted Basic Bee", {"gifted_basic"}),
        ):
            for switches in product((False, True), repeat=len(FILTERS)):
                enabled = tuple(name for name, checked in zip(FILTERS, switches) if checked)
                with self.subTest(text=text, enabled=enabled):
                    self.assert_roll(text, enabled, bool(matching.intersection((*enabled, "gifted_basic"))))

    def test_a_gifted_basic_from_an_egg_is_kept(self):
        prompts, items, _drags, status = replay(["Hasty Bee", "Gifted Basic Bee"], ())
        self.assertEqual(prompts, ["Gifted Basic Bee detected.\nPress OK to keep it and stop, or Cancel to continue rerolling."])
        self.assertEqual(items, ["royaljelly", "basicegg"])
        self.assertEqual((status["royal_jellies_used"], status["basic_eggs_used"], status["rolls"]), (1, 1, 2))
        self.assertEqual(status["result"], "stopped")

    def test_an_egg_without_a_gifted_basic_goes_on_with_royal_jelly(self):
        for shown, enabled, answer, asked in (
            ("Basic Bee", (*FILTERS, "gifted_basic"), True, 0),
            ("", (*FILTERS, "gifted_basic"), True, 0),
            ("Gifted Basic Bee", ("gifted_basic",), False, 1),
            ("Music Bee", (), True, 0),
            ("Gifted Hasty Bee", ("gifted_other",), False, 1),
        ):
            with self.subTest(shown=shown):
                prompts, items, _drags, _status = replay(["Hasty Bee", shown], enabled, answer)
                self.assertEqual(items, ["royaljelly", "basicegg", "royaljelly"])
                self.assertEqual(len(prompts), asked)

    def test_the_pause_filters_also_apply_to_an_egg(self):
        for shown, enabled in (
            ("Music Bee", ("legendary",)),
            ("Gifted Hasty Bee", ("gifted_other",)),
            ("Gifted Baslc Bee", ("gifted_other",)),  # misread, so not recognised as a Basic Bee
        ):
            with self.subTest(shown=shown):
                prompts, items, _drags, _status = replay(["Hasty Bee", shown], enabled)
                self.assertEqual(items, ["royaljelly", "basicegg"])
                self.assertEqual(len(prompts), 1)

    def test_cancel_continues_to_basic_egg(self):
        self.assert_roll("Gifted Fuzzy Bee", ("gifted_other",), should_pause=True, answer=False)

    def test_dialog_failure_keeps_the_bee(self):
        self.assert_roll("Gifted Music Bee", ("legendary",), should_pause=True, answer=None)


if __name__ == "__main__":
    unittest.main()
