"""Hotbar buff triggers and buff warnings, shared by the macro's hotbar and the Hotbar Buff tool.

A slot's buff trigger is one of:
  on_<buff>   use the slot only while the buff runs
  not_<buff>  use the slot only while it does not
  re_smoothie use the slot when Super Smoothie has run out
  re_glitter  use the slot when the slot's field has no field boost

A buff warning plays a sound when a timed buff's time left falls to its threshold (seconds), or when a
passive's stacks reach its threshold.
"""
import time

from modules.misc import appManager
from modules.screen import virtual_display

from modules.screen.buffWatch import BuffWatch, PASSIVES, TRIGGER_BUFFS
from modules.submacros.alarms import play_sound

BUFF_LABELS = {
    "scorching_star": "Scorching Star",
    "pop_star": "Pop Star",
    "gummy_star": "Gummy Star",
    "star_shower": "Star Shower",
    "x_flame": "X-Flame",
    "coconut_combo": "Coconut Combo",
    "gummy_baller": "Gummyballer",
    "gummy_morph": "Gummy Morph",
    "super_smoothie": "Super Smoothie",
    "precision": "Precision",
    "combo_buff": "Combo Buff",
}

TRIGGERS = (
    ["none"]
    + [f"{kind}_{buff}" for buff in TRIGGER_BUFFS for kind in ("on", "not")]
    + ["re_smoothie", "re_glitter"]
)

# buff -> (what the threshold counts, default threshold, most the buff can show)
WARNINGS = {
    "precision": ("seconds", 10, 60),
    "super_smoothie": ("seconds", 60, 1200),
    "combo_buff": ("seconds", 5, 30),
    "scorching_star": ("stacks", 25, 30),
    "pop_star": ("stacks", 25, 30),
    "star_shower": ("stacks", 35, 40),
    "coconut_combo": ("stacks", 35, 40),
}
DEFAULT_WARNING_VOLUME = 25
# A warning that is not set to play once repeats faster the further past its threshold the buff is.
REPEAT_SECONDS = (1, 5)


def triggerBuff(trigger):
    """The buff a trigger watches and whether it wants it running, or None for no trigger."""
    trigger = str(trigger or "none").lower()
    if trigger == "re_smoothie":
        return "super_smoothie", False
    if trigger == "re_glitter":
        return "glitter", False
    for kind, running in (("on_", True), ("not_", False)):
        if trigger.startswith(kind) and trigger[len(kind):] in TRIGGER_BUFFS:
            return trigger[len(kind):], running
    return None


def warningSettings(settings, buff):
    """(enabled, threshold, volume, sound file, play once) for a buff's warning."""
    kind, threshold, _ = WARNINGS[buff]
    prefix = f"buff_warn_{buff}"
    def number(key, default):
        try:
            return float(settings.get(key, default))
        except (TypeError, ValueError):
            return float(default)
    return (bool(settings.get(f"{prefix}_enabled", False)), number(f"{prefix}_threshold", threshold),
            number(f"{prefix}_volume", DEFAULT_WARNING_VOLUME), str(settings.get(f"{prefix}_sound", "") or "").strip(),
            bool(settings.get(f"{prefix}_play_once", False)))


def robloxInFront():
    """Whether the screen shows Roblox, so a missing icon means the buff is gone and not that it is covered."""
    return virtual_display.active() or appManager.isAppFocused("Roblox")


class BuffTriggers:
    def __init__(self, robloxWindow, playSound=play_sound, clock=time.monotonic, inFront=robloxInFront):
        self.inFront = inFront
        self.watch = BuffWatch(robloxWindow)
        self.playSound = playSound
        self.clock = clock
        # buff -> whether its warning already played since it last crossed its threshold, and when it last played
        self.warned = {}
        self.lastWarned = {}

    def read(self, buffs, glitterFields=()):
        """{buff: reading} for buffs: stacks or None for passives, seconds left / True / None for top bar buffs,
        and {"glitter": {field: shown}}. Buffs this display has no icons for are left out."""
        now = self.clock()
        buffs = {b for b in buffs if self.watch.supports(b)}
        readings = self.watch.readPassives([b for b in buffs if b in PASSIVES], now)
        top = [b for b in buffs if b not in PASSIVES and b != "glitter"]
        glitterFields = list(glitterFields) if self.watch.supports("glitter") else []
        if top or glitterFields:
            frame = self.watch.captureTop()
            readings.update(self.watch.readTop(top, frame))
            if glitterFields:
                readings["glitter"] = {f: self.watch.glitterShown(f, frame) for f in glitterFields}
        return readings

    def slotStates(self, slots):
        """slots is {slot: (trigger, field)}. Returns {slot: True when the trigger allows the slot, False when
        it does not, None when this display cannot read the trigger's buff}. Slots without a trigger are left out."""
        wanted = {slot: (triggerBuff(trigger), field) for slot, (trigger, field) in slots.items()}
        wanted = {slot: (w, field) for slot, (w, field) in wanted.items() if w}
        if not wanted:
            return {}
        if not self.inFront():
            # nothing can be read while another window covers Roblox, so no trigger lets a slot through
            return {slot: (False if self.watch.supports(w[0]) else None) for slot, (w, _) in wanted.items()}
        buffs = {w[0] for w, _ in wanted.values()}
        fields = {field for w, field in wanted.values() if w[0] == "glitter"}
        readings = self.read(buffs, fields)
        now = self.clock()
        states = {}
        for slot, ((buff, wantRunning), field) in wanted.items():
            if buff == "glitter":
                if "glitter" not in readings:
                    states[slot] = None
                    continue
                running = readings["glitter"].get(field, False)
            elif buff not in readings:
                states[slot] = None
                continue
            elif buff in PASSIVES:
                running = self.watch.passiveRunning(buff, readings[buff], now)
            else:
                running = readings[buff] is not None
            states[slot] = running == wantRunning
        return states

    def warn(self, settings):
        """Play the sound of each enabled warning whose buff has crossed its threshold."""
        enabled = {buff: warningSettings(settings, buff) for buff in WARNINGS}
        enabled = {buff: s for buff, s in enabled.items() if s[0]}
        if not enabled:
            return []
        if not self.inFront():
            return []
        readings = self.read(enabled)
        now = self.clock()
        played = []
        for buff, (_, threshold, volume, sound, playOnce) in enabled.items():
            kind, _, most = WARNINGS[buff]
            value = readings.get(buff)
            if value is None or value is True:
                self.warned[buff] = False
                continue
            if kind == "seconds":
                crossed = value <= threshold
                # how far from the threshold, 1 at it and 0 once the buff is about to end
                ratio = value / max(1, threshold)
            else:
                crossed = value >= threshold
                ratio = (most - value) / max(1, most - threshold)
            if not crossed:
                self.warned[buff] = False
                continue
            if volume <= 0:
                continue
            if playOnce:
                if self.warned.get(buff):
                    continue
            else:
                low, high = REPEAT_SECONDS
                delay = low + max(0.0, min(1.0, ratio)) * (high - low)
                if now - self.lastWarned.get(buff, float("-inf")) < delay:
                    continue
            if self.playSound(sound, volume) is None:
                continue # it did not start, so try again on the next pass
            self.warned[buff] = True
            self.lastWarned[buff] = now
            played.append(buff)
        return played
