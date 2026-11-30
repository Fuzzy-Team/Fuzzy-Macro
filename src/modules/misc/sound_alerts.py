"""Local sound alerts for buffs read off the buff bar.

The buff scans in modules/macro/events.py call SoundAlerts.update(setdat, name, qualifies) once per background
tick. `qualifies` is True when the buff meets the alert's condition, False when the buff bar was read
and it does not, and None when it could not be read. None never plays a sound and never re-arms an alert.
"""
import subprocess
from pathlib import Path

from modules.controls.sleep import pause_aware_time as time

SYSTEM_SOUNDS = Path("/System/Library/Sounds")
SOUND_NAMES = ("Basso", "Blow", "Bottle", "Frog", "Funk", "Glass", "Hero", "Morse", "Ping", "Pop", "Purr", "Sosumi", "Submarine", "Tink")
SOUND_FILES = {name.lower(): SYSTEM_SOUNDS / f"{name}.aiff" for name in SOUND_NAMES}

# A condition that stops being seen must stay unseen this long before the alert can play again, so a
# buff icon that flickers does not chatter. Repeating alerts play again after REPEAT_SECONDS.
REARM_SECONDS = 16
REPEAT_SECONDS = 5

# Setting key suffix -> default sound. Each alert has sound_alert_<name>, _repeat and _sound settings.
ALERTS = {"gummyball": "glass", "precision": "hero"}


def playSound(name, volumePercent):
    """Play a macOS system sound (a name from SOUND_NAMES, any case) without waiting for it to finish."""
    path = SOUND_FILES.get(str(name).lower())
    if path is None or not path.exists():
        print(f"Sound alert: no system sound named {name}")
        return
    try:
        subprocess.Popen(["afplay", "-v", str(min(100, max(0, volumePercent)) / 100), str(path)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        print(f"Sound alert: could not play {name} ({error})")


class SoundAlerts:
    def __init__(self, play=playSound):
        self.play = play
        self.state = {}  # name -> {"fired": bool, "seenAt": float, "playedAt": float}

    @staticmethod
    def enabled(setdat, name):
        return bool(setdat.get(f"sound_alert_{name}", False))

    def update(self, setdat, name, qualifies):
        if not self.enabled(setdat, name):
            self.state.pop(name, None)
            return
        if qualifies is None:
            return
        state = self.state.setdefault(name, {"fired": False, "seenAt": 0, "playedAt": 0})
        now = time.time()
        if not qualifies:
            if state["fired"] and now - state["seenAt"] >= REARM_SECONDS:
                state["fired"] = False
            return
        state["seenAt"] = now
        if state["fired"] and not (setdat.get(f"sound_alert_{name}_repeat", False) and now - state["playedAt"] >= REPEAT_SECONDS):
            return
        state["fired"] = True
        state["playedAt"] = now
        self.play(setdat.get(f"sound_alert_{name}_sound", ALERTS[name]), float(setdat.get("sound_alerts_volume", 50)))
