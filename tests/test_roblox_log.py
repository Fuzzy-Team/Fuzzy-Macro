"""What a rejoin learns from Roblox's own log."""
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from modules.misc import roblox_log

LOG_FOLDERS = roblox_log._log_folders  # conftest replaces it, so that no test reads the user's own logs

BEE_SWARM = "1537690962"
OLD, OPEN, NEW = (f"0.751.0.7511608_20261229T{start}Z_Player_{name}_last.log" for start, name in
                  (("180611", "aaaaa"), ("195416", "bbbbb"), ("200114", "ccccc")))
STAMP = "2026-12-29T20:18:54.291Z,1060.291382,9de9300,6,Info "


def request(place=BEE_SWARM):
    return STAMP + ("[FLog::GameJoinUtil] GameJoinUtil::joinGamePostPrivateServer: URL: https://gamejoin.roblox.com/v1/join-private-game "
                    f'BODY: {{"placeId":{place},"gameJoinAttemptId":"0"}}\n')


def answer(status, position=0):
    return (STAMP + "[FLog::GameJoinUtil] GameJoinUtil::makePlaceLauncherRequest, response: \n"
            f'14270\nstatus code: {{"jobId":"0","status":{status},"statusData":null,"message":null,"queuePosition":{position}}}\n')


JOINED = STAMP + "[FLog::Network] Replicator created for player 128.0.0.1|64700\n"
KICKED = STAMP + "[FLog::Network] Disconnect reason received: 267\n"
LEFT = STAMP + "[FLog::Network] Time to disconnect replication data: 4.376791\n"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(roblox_log.time, "monotonic", lambda: clock[0])

    def write(text, name=OPEN):
        with open(tmp_path / name, "a", encoding="utf-8") as f:
            f.write(text)

    return tmp_path, write, clock


def follow(tmp_path, place=BEE_SWARM):
    return roblox_log.JoinLog(place, [str(tmp_path)])


def test_a_queue_counts_once_it_has_lasted(folder):
    path, write, clock = folder
    log = follow(path)
    write(request() + answer(22, 3))
    log.read()
    assert not log.queued()
    clock[0] += 4
    write(answer(22, 2))
    log.read()
    assert not log.queued()
    clock[0] += 1
    assert log.queued() and log.queuePosition == "2" and not log.inGame


@pytest.mark.parametrize("then", [answer(2), JOINED, request()])
def test_a_place_that_frees_up_ends_the_queue(folder, then):
    path, write, clock = folder
    log = follow(path)
    write(request() + answer(22, 1) + then)
    log.read()
    clock[0] += 60
    assert not log.queued()


@pytest.mark.parametrize("left", [
    KICKED, LEFT, STAMP + "[FLog::Network] Connection lost: AckTimeout 1\n", STAMP + "[FLog::SingleSurfaceApp] leaveUGCGameInternal\n"])
def test_leaving_ends_the_queue_and_the_game(folder, left):
    path, write, clock = folder
    log = follow(path)
    write(request() + answer(22, 1))
    log.read()
    clock[0] += 60
    assert log.queued()
    write(left)
    log.read()
    assert not log.queued()
    write(JOINED)
    log.read()
    assert log.inGame
    write(left)
    log.read()
    assert not log.inGame


def test_a_new_request_leaves_the_game_it_was_in(folder):
    path, write, _ = folder
    log = follow(path)
    write(request() + answer(2) + JOINED + request())
    log.read()
    assert not log.inGame


def test_an_unknown_queue_position_is_left_out(folder):
    path, write, _ = folder
    log = follow(path)
    write(request() + answer(22, 0))
    log.read()
    assert log.queuePosition == ""


def test_a_join_counts_until_the_player_leaves(folder):
    path, write, _ = folder
    log = follow(path)
    write(LEFT + request() + answer(2))
    log.read()
    assert not log.inGame
    write(JOINED)
    log.read()
    assert log.inGame
    write(KICKED)
    log.read()
    assert not log.inGame


def test_what_was_there_before_the_link_is_ignored(folder):
    path, write, _ = folder
    write(request() + answer(2) + JOINED)
    write(request() + answer(22) + JOINED, OLD)
    log = follow(path)
    log.read()
    assert not log.inGame and not log.queued()
    write(JOINED)  # without a request since, this is still the earlier join
    log.read()
    assert not log.inGame


def test_a_roblox_that_starts_for_the_join_is_read_from_the_top(folder):
    path, write, _ = folder
    log = follow(path)
    write(request() + answer(2) + JOINED, NEW)
    log.read()
    assert log.inGame


def test_only_the_newest_player_logs_are_read(folder):
    path, write, _ = folder
    log = follow(path)
    write(request() + JOINED, NEW.replace("_last", "_CrashHandler_last"))
    log.read()
    assert not log.inGame
    # named so that sorting by the whole name would put the oldest last
    for day in range(1, 7):
        write(request() + JOINED if day == 1 else "", f"0.{760 - day}.0.1_202612{day:02}T100000Z_Player_ddddd_last.log")
    log.read()
    assert not log.inGame


@pytest.mark.parametrize("platform, where", [
    ("darwin", ["Library/Logs/Roblox"]),
    ("win32", ["Roblox/logs", "Packages/ROBLOXCORPORATION.ROBLOX_55nm5eh3cm0pr/LocalState/logs"]),
    ("linux", []),
])
def test_where_the_logs_are(tmp_path, monkeypatch, platform, where):
    monkeypatch.setattr(roblox_log.sys, "platform", platform)
    monkeypatch.setattr(roblox_log.os.path, "expanduser", lambda path: path.replace("~", str(tmp_path)))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for folder in where:
        (tmp_path / folder).mkdir(parents=True)
    assert [Path(folder) for folder in LOG_FOLDERS()] == [tmp_path / folder for folder in where]


def test_another_game_is_not_the_join(folder):
    path, write, clock = folder
    log = follow(path)
    write(request("17579225831") + answer(22) + JOINED)
    log.read()
    clock[0] += 60
    assert not log.inGame and not log.queued()
    # nor when it comes after the join
    write(request() + JOINED + request("17579225831") + JOINED)
    log.read()
    assert not log.inGame


def test_a_line_still_being_written_is_read_once_it_is_whole(folder):
    path, write, _ = folder
    log = follow(path)
    write(request() + JOINED[:60])
    log.read()
    assert not log.inGame
    write(JOINED[60:])
    log.read()
    assert log.inGame


def test_a_request_without_a_known_place_reports_nothing(folder):
    path, write, clock = folder
    log = follow(path)
    write(request().replace("placeId", "place") + answer(22) + JOINED)
    log.read()
    clock[0] += 60
    assert not log.inGame and not log.queued()


def test_another_open_roblox_does_not_change_the_join(folder):
    path, write, clock = folder
    write("")
    log = follow(path)
    write(request(), NEW)
    write(answer(22) + JOINED)
    log.read()
    clock[0] += 60
    assert not log.inGame and not log.queued()
    write(JOINED, NEW)
    log.read()
    for line in (KICKED, LEFT, request("17579225831")):
        write(line)
        log.read()
        assert log.inGame


def test_a_newer_request_in_another_log_is_the_join(folder):
    path, write, _ = folder
    log = follow(path)
    write(request() + JOINED)
    log.read()
    write(request(), NEW)
    log.read()
    assert not log.inGame
    write(JOINED, NEW)
    log.read()
    assert log.inGame


@pytest.mark.parametrize("gone", [True, False])
def test_a_log_that_can_no_longer_be_read_reports_nothing(folder, monkeypatch, gone):
    path, write, clock = folder
    log = follow(path)
    write(request() + answer(22))
    log.read()
    clock[0] += 60
    assert log.queued()
    if gone:
        (path / OPEN).unlink()
    else:
        monkeypatch.setattr(roblox_log, "open", MagicMock(side_effect=PermissionError), raising=False)
    log.read()
    assert not log.queued()
    # and it counts again once it can be read
    monkeypatch.undo()
    monkeypatch.setattr(roblox_log.time, "monotonic", lambda: clock[0])
    if not gone:
        write(answer(22))
        log.read()
        clock[0] += 60
        assert log.queued()


def test_another_log_that_cannot_be_read_does_not_change_the_join(folder, monkeypatch):
    path, write, _ = folder
    write("")
    log = follow(path)
    write(request() + JOINED, NEW)
    log.read()

    def refuse(name, mode):
        if str(name).endswith(OPEN):
            raise PermissionError
        return open(name, mode)

    monkeypatch.setattr(roblox_log, "open", refuse, raising=False)
    log.read()
    assert log.inGame


def test_no_log_reports_nothing(tmp_path):
    log = follow(tmp_path / "missing")
    log.read()
    assert not log.inGame and not log.queued()
