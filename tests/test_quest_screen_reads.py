import threading

import pytest

from modules.macro.quest_screen_reads import QuestScreenReads


class Counting:
    """A reader that notes every screen it is asked to read."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, screen):
        with self.lock:
            self.calls.append(screen["name"])
        return [screen["name"]]


def test_each_screen_is_read_once_however_often_it_is_asked_for():
    read = Counting()
    reads = QuestScreenReads(read)
    screens = [{"name": f"screen {n}"} for n in range(5)]
    for screen in screens:
        reads.add(screen)
    for _ in range(3):
        for screen in screens:
            assert reads.get(screen) == [screen["name"]]
    reads.stop()
    assert sorted(read.calls) == sorted(screen["name"] for screen in screens)


def test_a_screen_that_was_never_added_is_left_to_the_caller():
    reads = QuestScreenReads(Counting())
    assert reads.get({"name": "stranger"}) is None
    reads.stop()


def test_screens_not_started_when_the_read_ahead_stops_are_read_on_request():
    release = threading.Event()
    started = threading.Event()
    read = Counting()

    def slowFirst(screen):
        if screen["name"] == "first":
            started.set()
            release.wait(5)
        return read(screen)

    reads = QuestScreenReads(slowFirst)
    first, second = {"name": "first"}, {"name": "second"}
    reads.add(first)
    reads.add(second)
    assert started.wait(5)
    reads.stop()
    # the second screen was never started, so asking for it reads it here and now
    assert reads.get(second) == ["second"]
    release.set()
    assert reads.get(first) == ["first"]
    assert sorted(read.calls) == ["first", "second"]


def test_asking_for_a_screen_being_read_waits_for_that_read():
    release = threading.Event()
    started = threading.Event()
    read = Counting()

    def slow(screen):
        started.set()
        release.wait(5)
        return read(screen)

    reads = QuestScreenReads(slow)
    screen = {"name": "only"}
    reads.add(screen)
    assert started.wait(5)
    answer = []
    asker = threading.Thread(target=lambda: answer.append(reads.get(screen)))
    asker.start()
    asker.join(0.2)
    assert asker.is_alive()  # still waiting on the read in progress
    release.set()
    asker.join(5)
    assert answer == [["only"]]
    assert read.calls == ["only"]
    reads.stop()


def test_a_failed_read_is_raised_to_whoever_asks():
    def broken(screen):
        raise RuntimeError("no text engine")

    reads = QuestScreenReads(broken)
    screen = {"name": "bad"}
    reads.add(screen)
    with pytest.raises(RuntimeError, match="no text engine"):
        reads.get(screen)
    reads.stop()
