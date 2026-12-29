"""Short alert sounds, made here so they are the same on every platform."""
import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from array import array

from modules.logging import terminal

RATE = 22050
# (frequency in Hz, seconds) for each note
TONES = {
    "chime": ((880, 0.18), (1175, 0.18), (1568, 0.45)),
    "beep": ((1000, 0.25),),
    "alarm": ((1400, 0.15), (900, 0.15)) * 3,
}


def toneWav(name, volume):
    """The tone as WAV bytes, at a volume from 0 to 100."""
    try:
        volume = min(100, max(0, float(volume))) / 100
    except (TypeError, ValueError):
        volume = 0.5
    samples = array("h")
    for frequency, seconds in TONES.get(str(name).lower(), TONES["chime"]):
        count = int(RATE * seconds)
        for i in range(count):
            fade = min(1, i / 200, (count - i) / (count * 0.6))  # a hard start or end clicks
            samples.append(int(32000 * volume * fade * math.sin(2 * math.pi * frequency * i / RATE)))
    if sys.byteorder == "big":
        samples.byteswap()
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(samples.tobytes())
    return out.getvalue()


def _play(name, volume):
    path = None
    try:
        data = toneWav(name, volume)
        if sys.platform == "darwin":
            handle, path = tempfile.mkstemp(suffix=".wav")
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            subprocess.run(["afplay", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10)
        elif sys.platform == "win32":
            import winsound
            winsound.PlaySound(data, winsound.SND_MEMORY)
        elif sys.platform.startswith("linux"):
            # PulseAudio, PipeWire and plain ALSA; every desktop has at least one of their players
            player = next(filter(shutil.which, ("paplay", "pw-play", "aplay")), None)
            if player is None:
                raise OSError("no sound player was found")
            handle, path = tempfile.mkstemp(suffix=".wav")
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            subprocess.run([player, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        terminal.warn(f"Could not play the alert sound: {error}")
    finally:
        if path:
            os.unlink(path)


def playTone(name, volume):
    """Play a tone without holding up the caller."""
    threading.Thread(target=_play, args=(name, volume), daemon=True).start()
