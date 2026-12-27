"""/players: a picture of Roblox's player list, which Tab shows and hides.

Whether the list is open can't be asked, so the screen is captured, Tab is pressed, it is captured again and
Tab is pressed back. One capture has the list whichever way it started, and the list ends as it was.
"""
import queue
import threading
import time

from modules.logging import terminal

#seconds for the list to finish opening or closing
TOGGLE_SECONDS = 0.6
#the capture with the list has a name and a score per player more than the other one, at the least.
#Anything closer than this is scenery read differently twice.
MIN_EXTRA_CHARACTERS = 6

_lock = threading.Lock()


def takeRequests(requests):
    """Empty the /players queue and return the channels waiting for a picture, each once."""
    channels = []
    while requests is not None and not requests.empty():
        try:
            channel = requests.get_nowait()
        except queue.Empty: # the bot and the macro both read this queue
            break
        if channel not in channels:
            channels.append(channel)
    return channels


def _focusRoblox():
    from modules.misc import appManager
    from modules.screen import virtual_display
    if virtual_display.active() or appManager.isRobloxPlayerFocused():
        return True
    appManager.openApp("Roblox")
    time.sleep(0.5)
    return appManager.isRobloxPlayerFocused()


def _pressTab(kind="key"):
    from modules.controls.keyboard import keyboard
    if not _focusRoblox() or not keyboard.pagPress("tab", kind=kind):
        return False
    time.sleep(TOGGLE_SECONDS)
    return True


def _textAmount(image):
    """Letters and digits readable where the player list sits, at the top right."""
    from modules.screen.ocr import ocrRead
    width, height = image.size
    rows = ocrRead(image.crop((int(width * 0.65), 0, width, int(height * 0.55))))
    return sum(character.isalnum() for row in rows for character in row[1][0])


def _pickListImages(before, after):
    """The capture showing the list, or both when the text doesn't say which."""
    try:
        extra = _textAmount(after) - _textAmount(before)
    except Exception:
        terminal.exception("Could not read the player list captures")
        extra = 0
    if extra >= MIN_EXTRA_CHARACTERS:
        return [after]
    if extra <= -MIN_EXTRA_CHARACTERS:
        return [before]
    return [before, after]


def capturePlayerList(allowed=lambda: True):
    """Returns (message, images). No images means the message says why.
    allowed() is asked right before the first key press."""
    from modules.misc import appManager
    from modules.screen.screenshot import screenshotRobloxWindow

    if not appManager.isAppOpen("roblox"):
        return "Roblox isn't open, so there is no player list to show.", []
    with _lock:
        if not _focusRoblox():
            return "Could not bring Roblox to the front, so no keys were pressed.", []
        before = screenshotRobloxWindow()
        if not allowed():
            return "The macro started or stopped something before a key was pressed. Use /players again.", []
        if not _pressTab():
            return "Could not press Tab in Roblox, so the player list was not changed.", []
        try:
            after = screenshotRobloxWindow()
        finally:
            try:
                # "cleanup" also goes through on the virtual display after Stop. A pause still holds it back.
                restored = _pressTab("cleanup")
            except Exception:
                terminal.exception("Could not put the player list back")
                restored = False
    images = _pickListImages(before, after)
    message = "Player list" if len(images) == 1 else \
        "Could not tell which picture has the player list, so here are both (before and after pressing Tab)."
    if not restored:
        message += " The list could not be put back; press Tab in the game to switch it."
    return message, images
