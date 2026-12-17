"""Countdown alarms for the Alarms tool.

Alarms live in the profile's `alarms` setting as dicts with id, name, duration (seconds),
repeat, alert ("sound", "voice" or "off"), keybind and start_with_macro. The clock only
holds what is running. A finished alarm alerts until it is silenced or reset.
"""
import base64
import os
import subprocess
import sys
import threading
import time

from modules.misc import settingsManager

TICK_SECONDS = 0.25
# Pause between alerts, so a sound or a spoken name doesn't run into the next one.
ALERT_GAP_SECONDS = 0.5
MAC_SOUND = "/System/Library/Sounds/Glass.aiff"


def _alert_command(alert, name):
    if sys.platform == "darwin":
        return ["say", "--", name] if alert == "voice" else sound_command()
    if alert == "voice":
        # Only base64 characters enter the script, so the name is never program text. Quoting it
        # instead would break on the curly quotes PowerShell also treats as quote marks.
        literal = base64.b64encode(name.encode("utf-8")).decode("ascii")
        script = ("Add-Type -AssemblyName System.Speech; "
                  "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak("
                  f"[System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{literal}')))")
    else:
        script = "[System.Media.SystemSounds]::Exclamation.Play(); Start-Sleep -Milliseconds 900"
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def local_sound_path(path):
    """path when it is an existing file on this computer, else "" for the system alert sound. Network
    paths and URLs are never played, whatever a profile holds."""
    path = str(path or "").strip()
    if not path or path.startswith(("\\\\", "//")) or "://" in path or not os.path.isfile(path):
        return ""
    return os.path.abspath(path)


def sound_command(path="", volume=100):
    """A command that plays a sound file at volume (0-100), or the system alert sound when path is empty."""
    volume = max(0.0, min(100.0, float(volume))) / 100
    if sys.platform == "darwin":
        return ["afplay", "-v", f"{volume:.2f}", path or MAC_SOUND]
    # Only base64 characters enter the script, so the path is never program text.
    literal = base64.b64encode((path or "").encode("utf-8")).decode("ascii")
    script = ("Add-Type -AssemblyName PresentationCore; "
              f"$path = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{literal}')); "
              "if (-not $path) { $path = Join-Path $env:WINDIR 'Media\\Windows Exclamation.wav' }; "
              "$player = New-Object System.Windows.Media.MediaPlayer; "
              f"$player.Volume = {volume:.2f}; $player.Open([Uri]$path); "
              "for ($i = 0; $i -lt 40 -and -not $player.NaturalDuration.HasTimeSpan; $i++) { Start-Sleep -Milliseconds 50 }; "
              "$player.Play(); "
              "$ms = if ($player.NaturalDuration.HasTimeSpan) { $player.NaturalDuration.TimeSpan.TotalMilliseconds } else { 1500 }; "
              "Start-Sleep -Milliseconds ([int][Math]::Min($ms, 10000)); $player.Close()")
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def play_sound(path="", volume=100):
    """Start playing a sound without waiting for it. Returns the process, or None when it could not start."""
    path = local_sound_path(path)
    try:
        return subprocess.Popen(sound_command(path, volume), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        print(f"Could not play the sound {path or 'alert'}: {error}")
        return None


class AlarmClock:
    def __init__(self):
        self._lock = threading.RLock()
        # id -> {"remaining": seconds left while stopped, "deadline": monotonic end while running or None,
        # "created": when the entry was made}
        self._runtime = {}
        # id -> (name, alert) for each alarm that has finished and not been silenced
        self._alerting = {}
        self._tick_thread = None
        self._alert_thread = None

    def _config(self):
        alarms = settingsManager.loadAllSettings().get("alarms")
        if not isinstance(alarms, list):
            return {}
        # An imported profile can hold anything, so only entries with a text id count.
        return {a["id"]: a for a in alarms if isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"]}

    @staticmethod
    def _duration(alarm):
        try:
            return max(1.0, float(alarm.get("duration", 60)))
        except (TypeError, ValueError):
            return 60.0

    def _ensure_tick_thread(self):
        if not (self._tick_thread and self._tick_thread.is_alive()):
            self._tick_thread = threading.Thread(target=self._tick_loop, daemon=True)
            self._tick_thread.start()

    def start(self, alarm_id):
        alarm = self._config().get(alarm_id)
        if not alarm:
            return {"ok": False, "message": "Alarm not found."}
        with self._lock:
            state = self._runtime.setdefault(
                alarm_id, {"remaining": self._duration(alarm), "deadline": None, "created": time.monotonic()})
            if state["deadline"] is None:
                state["remaining"] = state["remaining"] if state["remaining"] > 0 else self._duration(alarm)
                state["deadline"] = time.monotonic() + state["remaining"]
        self._ensure_tick_thread()
        return {"ok": True}

    def pause(self, alarm_id):
        with self._lock:
            state = self._runtime.get(alarm_id)
            if state and state["deadline"] is not None:
                state["remaining"] = max(0.0, state["deadline"] - time.monotonic())
                state["deadline"] = None
        return {"ok": True}

    def silence(self, alarm_id):
        with self._lock:
            self._alerting.pop(alarm_id, None)
        return {"ok": True}

    def reset(self, alarm_id):
        """Silence the alarm and count down again from its full duration."""
        alarm = self._config().get(alarm_id)
        if not alarm:
            self.silence(alarm_id)
            return {"ok": False, "message": "Alarm not found."}
        # Silencing and restarting in one hold, so an alert can't start between them.
        with self._lock:
            self._alerting.pop(alarm_id, None)
            self._runtime[alarm_id] = {"remaining": self._duration(alarm), "deadline": None, "created": time.monotonic()}
        return self.start(alarm_id)

    def start_with_macro(self):
        for alarm_id, alarm in self._config().items():
            if alarm.get("start_with_macro"):
                self.start(alarm_id)

    def status(self):
        """Per alarm: seconds left, whether it is counting down, and whether it is alerting."""
        config = self._config()
        now = time.monotonic()
        rows = []
        with self._lock:
            for alarm_id, alarm in config.items():
                state = self._runtime.get(alarm_id)
                running = bool(state and state["deadline"] is not None)
                if running:
                    remaining = max(0.0, state["deadline"] - now)
                else:
                    remaining = state["remaining"] if state else self._duration(alarm)
                rows.append({"id": alarm_id, "remaining": remaining, "running": running,
                             "alerting": alarm_id in self._alerting})
        return rows

    def _tick_loop(self):
        config, loaded_at = {}, 0.0
        while True:
            # Settings are a file read, so look for edits once a second rather than every tick.
            refresh = time.monotonic() - loaded_at >= 1
            if refresh:
                loaded_at = time.monotonic()
                config = self._config()
            with self._lock:
                if refresh:
                    # Only a fresh read can say an alarm was deleted. An entry made after the read began
                    # may belong to an alarm the read didn't see, so it stays.
                    for alarm_id in [i for i, state in self._runtime.items() if i not in config and state["created"] < loaded_at]:
                        del self._runtime[alarm_id]
                    for alarm_id in set(self._alerting) - set(config) - set(self._runtime):
                        del self._alerting[alarm_id]
                now = time.monotonic()
                for alarm_id, state in self._runtime.items():
                    alarm = config.get(alarm_id)
                    if alarm is None or state["deadline"] is None or state["deadline"] > now:
                        continue
                    alert = alarm.get("alert", "sound")
                    if alert in ("sound", "voice"):
                        self._alerting[alarm_id] = (str(alarm.get("name") or "Alarm"), alert)
                    if alarm.get("repeat"):
                        state["deadline"] = now + self._duration(alarm)
                    else:
                        state["deadline"], state["remaining"] = None, 0.0
                if self._alerting and not (self._alert_thread and self._alert_thread.is_alive()):
                    self._alert_thread = threading.Thread(target=self._alert_loop, daemon=True)
                    self._alert_thread.start()
                # Keep going while an alert plays, so a deleted alarm's alert is still pruned.
                idle = not self._alerting and not any(state["deadline"] is not None for state in self._runtime.values())
                if idle:
                    self._tick_thread = None
                    return
            time.sleep(TICK_SECONDS)

    def _alert_loop(self):
        while True:
            with self._lock:
                alerts = list(self._alerting.items())
            if not alerts:
                return
            for alarm_id, (name, alert) in alerts:
                self._play(alarm_id, name, alert)
            time.sleep(ALERT_GAP_SECONDS)

    def _play(self, alarm_id, name, alert):
        try:
            process = subprocess.Popen(_alert_command(alert, name), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as error:
            print(f"Could not play the alarm {alert}: {error}")
            time.sleep(1)
            return
        # Cut the alert short as soon as the alarm is silenced.
        while process.poll() is None:
            with self._lock:
                silenced = alarm_id not in self._alerting
            if silenced:
                process.terminate()
                break
            time.sleep(0.1)
        process.wait()
