from types import SimpleNamespace


def test_bpc_reads_display_p3_and_warm_pollen_bars(monkeypatch):
    from modules.submacros import backpack

    def read(rgb):
        monkeypatch.setattr(backpack, "getPixelColor", lambda x, y: rgb)
        return backpack.bpc(0, 0)

    # Standard sRGB stops and overfilled red stay accurate
    assert read((0xF7, 0x00, 0x17)) == 100
    assert read((255, 0, 0)) == 100
    assert read((220, 43, 42)) == 95
    assert read((0x6E, 0xC1, 0x6A)) == 50
    assert read((0x43, 0xFC, 0x84)) == 10

    # Display P3 (macOS Retina) and True Tone / Night Shift red full-bar shifts
    assert read((227, 49, 43)) == 100
    assert read((227, 46, 36)) == 100
    assert read((227, 40, 25)) == 100
    assert read((227, 57, 37)) == 100
    assert read((225, 65, 30)) == 100
    assert read((176, 88, 66)) == 85
    assert read((155, 120, 81)) == 75
    assert read((130, 191, 115)) == 50
    assert read((129, 249, 145)) == 10

    # Empty bar, text, warm grays, and unrelated world/HUD colors must still read as 0
    for rgb in (
        (65, 65, 65),
        (45, 45, 48),
        (110, 108, 105),
        (135, 125, 100),
        (140, 135, 105),
        (140, 140, 105),
        (255, 255, 255),
        (0, 0, 0),
        (130, 185, 225),
        (255, 210, 60),
        (240, 225, 95),
        (135, 95, 55),
    ):
        assert read(rgb) == 0, f"unexpected pollen reading for {rgb}"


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
