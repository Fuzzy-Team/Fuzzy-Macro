import ast
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from modules.macro import inventory

# The box a live run got when it meant to use Glitter: the click landed on the row below.
USE_GLUE_BOX = Path(__file__).with_name("use-glue-box.png")


@pytest.fixture
def host(monkeypatch):
    """Clicks into an inventory that answers with the boxes a test queues up."""
    state = SimpleNamespace(boxes=[], answers=[], searches=0, box=True, noWorks=True, stale=[])
    monkeypatch.setattr(inventory.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(inventory, "mouse", SimpleNamespace(
        moveTo=lambda *a, **k: None, moveBy=lambda *a, **k: None, click=lambda: None))
    monkeypatch.setattr(inventory, "mssScreenshot", lambda *args: state.boxes.pop(0) if len(state.boxes) > 1 else state.boxes[0])
    # A test queues one line of text, or (text, left, top) pieces for what OCR read separately
    def ocrRead(image):
        if isinstance(image, str):
            return [([], (image, 1))]
        return [([(x, y), (x + 60, y), (x + 60, y + 30), (x, y + 30)], (text, 1)) for text, x, y in image]

    monkeypatch.setattr(inventory.ocr, "ocrRead", ocrRead)

    class Host(inventory.InventoryMixin):
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1112, multi=1)
        logger = SimpleNamespace(webhook=lambda *a, **k: None)

        def inventoryInteraction(self):
            return nullcontext()

        def checkPauseAndWait(self, stop_event=None):
            return False

        def _findItemInInventory(self, itemName, stop_event=None):
            state.searches += 1
            return (40, 300)

        def toggleInventory(self, mode):
            pass

        def clickYes(self, detectOnly=False):
            if detectOnly:
                return state.box
            state.answers.append("yes")
            return True

        def _noButton(self):
            return state.stale[0] if state.stale else None

        def clearBlockingPopups(self):
            state.answers.append("stale no")
            if state.noWorks:
                state.stale.clear()

        def clickNo(self):
            state.answers.append("no")
            return state.noWorks

    host = Host()
    host.state = state
    return host


def test_reads_the_item_from_a_real_box(monkeypatch, host):
    real = Image.open(USE_GLUE_BOX).convert("RGB")
    monkeypatch.undo()
    monkeypatch.setattr(inventory.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(inventory, "mssScreenshot", lambda *args: real)
    assert host._otherItemInBox("glitter") == "glue"
    assert host._otherItemInBox("glue") is None


def test_never_accepts_a_box_for_another_item(host):
    host.state.boxes = ["Use Glue?", "Use Glue?"]
    assert host.useItemInInventory("glitter") is False
    assert host.state.answers == ["no", "no"]


def test_searches_again_after_the_wrong_box(host):
    host.state.boxes = ["Use Glue?", "Use Glitter?"]
    assert host.useItemInInventory("glitter") is True
    assert host.state.answers == ["no", "yes"]
    assert host.state.searches == 2


@pytest.mark.parametrize("item, box", [
    ("field dice", "Use Field Dice?"),
    ("coconut", "Use a Coconut?"),
    ("gumdrops", "Use Gumdrop?"),
    ("whirligig", ""),
    ("whirligig", "Snowman House"),
    ("gumdrops", "Use Gumdrops?"),
    ("oil", "Use an Oil?"),
    ("glitter", "Useful"),
])
def test_accepts_its_own_box_and_boxes_it_cannot_read(host, item, box):
    host.state.boxes = [box]
    assert host.useItemInInventory(item) is True
    assert host.state.answers == ["yes"]


def test_red_extract_does_not_pass_as_blue(host):
    host.state.boxes = ["Use Red Extract?"] * 2
    assert host.useItemInInventory("blue extract") is False
    assert host.state.answers == ["no", "no"]


def test_stops_when_no_cannot_be_clicked(host):
    host.state.boxes = ["Use Glue?"]
    host.state.noWorks = False
    assert host.useItemInInventory("glitter") is False
    assert host.state.answers == ["no"]
    assert host.state.searches == 1


def test_words_with_no_box_on_screen_do_not_use_the_item_twice(host):
    host.state.boxes = ["Use Honey"]
    host.state.box = host.state.noWorks = False
    assert host.useItemInInventory("glitter") is False
    assert "yes" not in host.state.answers
    assert host.state.searches == 1


@pytest.mark.parametrize("box", ["Sticker Planter?", "PLACE STICKER PLANTER?", "Plaoe Sticker Planter?", "", "Pl@#e", "Place Stlcker\u00a7 Planter"])
def test_a_planter_box_that_does_not_name_the_planter_gets_a_no(host, box):
    host.state.boxes = [box]
    assert host.useItemInInventory("ticketplanter", 40, 300) is False
    assert host.state.answers == ["no", "no"]


@pytest.mark.parametrize("item", ["ticketplanter", "glitter"])
@pytest.mark.parametrize("shown", [1, 2])
def test_a_wrong_title_seen_before_its_buttons_gets_a_no(host, item, shown):
    host.state.boxes = ["Place Sticker Planter?"]
    looks = []
    host.clickYes = lambda detectOnly=False: looks.append(1) or len(looks) > shown if detectOnly else host.state.answers.append("yes") or True
    assert host.useItemInInventory(item, 40, 300) is False
    assert host.state.answers == ["no", "no"]


@pytest.mark.parametrize("item, box", [
    ("festiveplanter", "Use a Festive Bean?"), ("stickerplanter", "Use a Stinger?"), ("plasticplanter", "Use Plastic Planter?"),
    ("paperplanter", [("Place Planter", 120, 50), ("of Plenty?", 160, 90)]),
    ("paperplanter", [("Place Planter", 120, 50)]), ("festiveplanter", "Us a Festive Bean?"),
    ("redclayplanter", [("Place Blue Clay", 120, 50), ("Planter?", 160, 90)])])
def test_a_near_or_partial_title_never_places_a_planter(host, item, box):
    host.state.boxes = [box]
    assert host.useItemInInventory(item, 40, 300) is False
    assert host.state.answers == ["no", "no"]


@pytest.mark.parametrize("boxes, answers", [
    (["Place Sticker Planter?"], ["no"]), (["Place Sticker Planter?", ""], ["no"]), (["Use Glue?"], ["no"]),
    (["Place Sticker Planter?", "Use Glitter?"], ["yes"])])
def test_a_wrong_title_is_remembered_when_its_buttons_are_not_seen(host, boxes, answers):
    host.state.boxes, host.state.box, host.state.noWorks = boxes, False, False
    assert host.useItemInInventory("glitter", 40, 300) is (answers == ["yes"])
    assert host.state.answers == answers


def test_a_title_that_shows_late_still_places_the_planter(host):
    host.state.boxes = ["", "", "Place Ticket Planter?"]
    assert host.useItemInInventory("ticketplanter", 40, 300) is True
    assert host.state.answers == ["yes"]


@pytest.mark.parametrize("box, item", [
    ("PLACE PLASTIC PLANTER?", "plasticplanter"), ("Plastic Planter?", "plasticplanter"), ("Plaoe Plastic Planter?", "plasticplanter"),
    ("P1ace Plastlc Planter?", "plasticplanter"), ("Place P1astic Planter?", "plasticplanter"), ("Place Red Clay Pianter?", "redclayplanter"),
    ([("Place Heat-Treated", 100, 50), ("Planter?", 180, 90)], "heattreatedplanter"),
    ([("Place Planter", 120, 50), ("of Plenty?", 160, 90)], "planterofplentyplanter"), ([("Place", 100, 50), ("Hydroponic", 200, 51), ("Planter", 160, 90)], "hydroponicplanter"),
    ([("House", 10, 0), ("Place Festlve", 120, 50), ("Planter?", 160, 90)], "festiveplanter"), ("Place Planter Of Plenty?", "planterofplentyplanter")])
def test_a_misread_or_wrapped_title_still_places_its_own_planter(host, box, item):
    host.state.boxes = [box]
    assert host.useItemInInventory(item, 40, 300) is True
    assert host.state.answers == ["yes"]


@pytest.mark.parametrize("wanted", sorted(inventory.PLANTER_ITEMS))
def test_every_planter_title_fits_only_its_own_planter(host, wanted):
    assert host._namedPlanter([wanted]) == wanted


def test_reads_a_title_split_and_returned_out_of_order(host):
    host.state.boxes = [[("Glue?", 240, 80), ("Use", 160, 81)]] * 2
    assert host.useItemInInventory("glitter") is False
    assert host.state.answers == ["no", "no"]


def test_ignores_words_behind_the_box(host):
    host.state.boxes = [[("House", 10, 0), ("Use Glitter?", 160, 80)]]
    assert host.useItemInInventory("glitter") is True
    assert host.state.answers == ["yes"]


def test_reads_a_title_with_no_space(host):
    host.state.boxes = ["UseGlue?"] * 2
    assert host.useItemInInventory("glitter") is False
    assert host.state.answers == ["no", "no"]


@pytest.mark.parametrize("item", ["plasticplanter", None])
def test_a_box_that_was_already_up_never_gets_the_yes(host, item):
    host.state.stale, host.state.boxes = [(1, 1)], ["Place Plastic Planter?"]
    assert host.useItemInInventory(item, 40, 300) is True
    assert host.state.answers == ["stale no", "yes"]


def test_a_box_that_stays_up_is_left_without_a_yes(host):
    host.state.stale, host.state.noWorks = [(1, 1)], False
    assert host.useItemInInventory("plasticplanter", 40, 300) is False
    assert "yes" not in host.state.answers


@pytest.mark.parametrize("asked, wanted, answers", [
    ("Place Paper Planter?", "plasticplanter", ["no", "no"]), ("Place Sticker Planter?", "ticketplanter", ["no", "no"]),
    ("Place Ticker Planter?", "ticketplanter", ["no", "no"]),
    ("Use Loaded Dice?", "plasticplanter", ["no", "no"]), ("Place Ticket Planter?", "ticketplanter", ["yes"]),
    ("Place Heat-Treated Planter?", "heattreatedplanter", ["yes"]), ("Place Planter of Plenty?", "planterofplentyplanter", ["yes"]),
    ("Place Plastlc Planter?", "plasticplanter", ["yes"])])
def test_a_planter_is_only_placed_from_its_own_box(host, asked, wanted, answers):
    host.state.boxes = [asked, asked]
    host.useItemInInventory(wanted, 40, 300)
    assert host.state.answers == answers


def test_every_caller_names_the_item():
    root = Path(__file__).resolve().parent.parent
    unnamed, calls = [], 0
    for folder in ("src/modules", "paths", "settings"):
        for path in (root / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if "useItemInInventory(" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "useItemInInventory":
                    calls += 1
                    if not node.args and "itemName" not in [keyword.arg for keyword in node.keywords]:
                        unnamed.append(f"{path.name}:{node.lineno}")
    assert calls > 5 and unnamed == []


FAILED_READ = [[[""], ["", 0]]]  # what ocrRead returns when the text reader fails


@pytest.mark.parametrize("item, title, answer", [
    ("glitter", "Use Glitter?", "yes"), ("ticketplanter", "Place Ticket Planter?", "yes"), ("glitter", "Use Glue?", "no")])
def test_a_failed_read_is_tried_again(host, monkeypatch, item, title, answer):
    reads = []
    monkeypatch.setattr(inventory.ocr, "ocrRead", lambda image: reads.append(1) or (
        FAILED_READ if len(reads) % 2 else [([], (title, 1))]))
    host.state.boxes = [""]
    host.useItemInInventory(item)
    assert set(host.state.answers) == {answer}


def test_a_planter_box_that_never_reads_is_answered_no(host, monkeypatch):
    monkeypatch.setattr(inventory.ocr, "ocrRead", lambda image: FAILED_READ)
    host.state.boxes = [""]
    assert host.useItemInInventory("ticketplanter") is False
    assert set(host.state.answers) == {"no"}
