from types import SimpleNamespace

import pytest


def _make_convert_host(monkeypatch, prompts, backpacks, convert_balloon="never"):
    from modules.macro import hive

    now = [1000.0]

    def fake_sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(hive, "time", SimpleNamespace(time=lambda: now[0], sleep=fake_sleep))
    monkeypatch.setattr(hive.mouse, "click", lambda: None)

    presses = []
    prompt_iter = iter(prompts)
    last_prompt = [prompts[-1]]
    bag_iter = iter(backpacks)
    last_bag = [backpacks[-1]]

    def next_prompt():
        try:
            last_prompt[0] = next(prompt_iter)
        except StopIteration:
            pass
        return last_prompt[0]

    def next_bag():
        try:
            last_bag[0] = next(bag_iter)
        except StopIteration:
            pass
        return last_bag[0]

    host = hive.HiveMixin()
    host.setdat = {
        "convert_balloon": convert_balloon,
        "convert_wait": 0,
        "max_convert_time": 5,
        "Auto_Field_Boost": False,
        "inactive_honey_reset": False,
        "disable_tool_at_hive": True,
    }
    host.startHoneyUnchecked = False
    host.enableNightDetection = False
    host.resetsWithoutHive = None
    host.conversions = 0
    host.keyboard = SimpleNamespace(press=lambda key, delay=0.02: presses.append((key, delay)))
    host.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.hourlyReport = SimpleNamespace(addHourlyStat=lambda *args: None)
    host.buffDetector = SimpleNamespace(getBuffsWithImage=lambda buffs: [0])
    host.isBesideEImage = lambda *args, **kwargs: True
    host.isBesideE = lambda *args, **kwargs: False
    host.set_task_status = host.clear_task_status = lambda *args, **kwargs: None
    host.liveGatherReportEnabled = host.checkPauseAndWait = lambda: False
    host.isBalloonEveryDue = host.stingerHuntOn = host.stingerHuntDue = lambda: False
    host.useQuestItems = host.saveTiming = host.useInventoryTimers = lambda *args: None
    host.convertSecsToMinsAndSecs = str
    host.getHoney = lambda: 0
    host.getTextBesideE = next_prompt
    host.getBackpack = next_bag
    return host, presses, now


def test_convert_does_not_exit_before_making_honey_when_backpack_reads_zero(monkeypatch):
    # Prompt stays "make honey" for two loop iterations while backpack reads 0, then starts
    # converting and finishes with the "pollen" prompt.
    host, presses, _ = _make_convert_host(
        monkeypatch,
        prompts=["make honey", "make honey", "stop making honey", "to make honey, collect pollen"],
        backpacks=[0],
        convert_balloon="never",
    )

    assert host.convert() is True
    # 3 initial attempts + 2 loop retries on "make honey", all with the 0.08s hold
    assert presses == [("e", 0.08)] * 5
    assert host.conversions == 1


def test_convert_without_balloon_ignores_transient_zero_and_stops_after_5s_empty(monkeypatch):
    # Brief 0 reading during conversion must not abort; a steady 5s empty reading while
    # "stop making honey" remains (e.g. a hive balloon) ends the backpack-only convert.
    prompts = ["stop making honey"] * 10
    # 4 reads of 0 (one loop iteration), then 80 (resets timer), then steady 0s
    backpacks = [0, 0, 0, 0, 80, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    host, _, now = _make_convert_host(monkeypatch, prompts=prompts, backpacks=backpacks, convert_balloon="never")
    host.isBesideE = lambda *args, **kwargs: True
    iterations = [0]

    def tick_timers():
        iterations[0] += 1
        now[0] += 3.0

    host.useInventoryTimers = tick_timers

    assert host.convert() is True
    # Iteration 1: backpack 0 starts timer (t=1004); Iteration 2: backpack 80 resets timer (t=1007);
    # Iteration 3: backpack 0 starts timer (t=1010); Iteration 4: t=1013 (3s < 5s);
    # Iteration 5: t=1016 (6s >= 5s) -> breaks cleanly.
    assert iterations[0] == 5
    assert host.conversions == 1


EMPTY = "to make honey, collect pollen from flowers"


def _join(monkeypatch, prompts, honeyAtClaim=100, honey=100):
    """Seconds and E presses of the convert after a claim."""
    host, presses, now = _make_convert_host(monkeypatch, prompts=prompts, backpacks=[0])
    host.setdat["convert_wait"] = 5
    host.isBesideE = lambda include, exclude, log=False: "stop" in host.getTextBesideE()
    host.readHoney = lambda: honey
    assert host.convert(bypass=True, honeyAtClaim=honeyAtClaim) is True
    assert host.conversions == 1
    assert all(key == "e" for key, _ in presses)
    return now[0] - 1000, len(presses)


def test_a_join_with_nothing_to_convert_does_not_wait(monkeypatch):
    assert _join(monkeypatch, [EMPTY]) == (0, 0)


def test_a_missed_read_after_an_empty_join_does_not_walk_off_the_pad_on_windows(monkeypatch):
    from modules.macro import hive
    steps = []
    monkeypatch.setattr(hive.sys, "platform", "win32")
    monkeypatch.setattr(hive.HiveMixin, "walkStuds", lambda self, key, studs: steps.append(key), raising=False)
    _join(monkeypatch, [EMPTY, "", EMPTY])
    assert not steps


@pytest.mark.parametrize("honeyAtClaim, honey", [(100, 130), (100, None), (None, None)])
def test_a_join_waits_when_honey_still_comes_in_or_cannot_be_read(monkeypatch, honeyAtClaim, honey):
    # Seen in the game: 378,669 honey came in while the prompt already asked for pollen
    assert 5 <= _join(monkeypatch, [EMPTY], honeyAtClaim, honey)[0] <= 8


@pytest.mark.parametrize("prompts", [
    ["make honey", "stop making honey", "stop making honey", EMPTY],
    # so little pollen that it is gone a second after pressing E
    ["make honey", EMPTY],
    # the first read was wrong, or the prompt had not caught up
    ["", "", EMPTY, "make honey", "stop making honey", EMPTY],
    [EMPTY, "make honey", "stop making honey", EMPTY],
])
def test_a_join_that_converts_still_waits_for_the_last_pollen(monkeypatch, prompts):
    seconds, presses = _join(monkeypatch, prompts)
    assert 6 <= seconds <= 20 and presses


def test_a_normal_convert_still_waits_when_the_prompt_is_already_done(monkeypatch):
    host, presses, now = _make_convert_host(monkeypatch, prompts=[EMPTY], backpacks=[0])
    host.setdat["convert_wait"] = 5
    assert host.convert() is True
    assert (now[0] - 1000, len(presses)) == (8, 3)


@pytest.mark.parametrize("alwaysRejoin, converted, location, reset", [
    (True, True, "spawn", False), (True, True, "rose", True), (True, False, "spawn", True), (False, False, "spawn", True)])
def test_starting_only_resets_when_the_join_did_not_convert(monkeypatch, alwaysRejoin, converted, location, reset):
    pytest.importorskip("mss")
    from modules.macro import core
    monkeypatch.setattr(core.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(core.FailureRecorder, "start", lambda self: self)
    monkeypatch.setattr(core.appManager, "openApp", lambda app: True)
    monkeypatch.setattr(core, "is_stopped", lambda: False)
    monkeypatch.setattr(core, "benchmarkMSS", lambda: True)
    monkeypatch.setattr(core.screen_stream, "problem", lambda: None)
    nothing = lambda *args, **kwargs: None
    calls = []

    def rejoin():
        host.conversions += converted
        return True

    def checkStartHoney():
        assert host.startHoneyUnchecked
        calls.append("check")

    host = SimpleNamespace(
        logger=SimpleNamespace(), resetAFBSessionTimings=nothing, tadAltSync=SimpleNamespace(initialize_alts=nothing),
        setdat={"always_rejoin": alwaysRejoin}, run=None, location=location, conversions=3, startHoneyUnchecked=False,
        hourlyReport=SimpleNamespace(loadHourlyReportData=nothing, reportHour=1, setSessionStats=nothing,
                                     hourlyReportStats={"start_time": 0, "start_honey": 0}),
        robloxWindow=SimpleNamespace(multi=1, mx=0, my=0, mw=1440, mh=900), background=nothing, hourlyReportBackground=nothing,
        setRobloxWindowInfo=nothing, startDetect=nothing, getSettledHoney=lambda: 5, saveTiming=nothing,
        rejoin=rejoin, checkStartHoney=checkStartHoney, reset=lambda convert: calls.append("reset"))
    assert core.macro.start(host) is True
    assert calls == (["reset"] if reset else ["check"])
    assert host.startHoneyUnchecked is False
