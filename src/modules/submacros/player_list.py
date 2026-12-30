"""/players: a picture of the People page in Roblox's menu, which Esc opens and closes.

Bee Swarm Simulator hides Roblox's own player list, so Tab shows nothing there. The menu opens on People,
which lists everyone in the server. It is captured and closed again, and the close is checked.
"""
import queue
import sys
import threading
import time

from modules.logging import terminal

#seconds for the menu to finish opening or closing
TOGGLE_SECONDS = 1.0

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


def _robloxHasFocus():
    from modules.misc import appManager
    if sys.platform == "darwin":
        return appManager.isRobloxPlayerFocused(assumeOnFailure=False)
    return appManager.isRobloxPlayerFocused()


def _inFront():
    """Whether keys reach Roblox and a capture shows it. The virtual display holds only Roblox, and there the
    macro's pause and Stop gate the keys. Only the macro process has that gate, so /players must not capture
    from another process while the display is on."""
    from modules.screen import virtual_display
    return virtual_display.active() or _robloxHasFocus()


def focusRoblox(trustDisplay=True):
    """Bring Roblox to the front. False when keys would still go to another app. trustDisplay is for
    the macro process, see _inFront()."""
    from modules.misc import appManager
    inFront = _inFront if trustDisplay else _robloxHasFocus
    if inFront():
        return True
    appManager.openApp("Roblox")
    time.sleep(0.5)
    return inFront()


def _windowVisible():
    """Without a game window the capture would be the whole desktop."""
    from modules.misc import appManager
    from modules.screen import virtual_display
    return virtual_display.active() or appManager.robloxWindowVisible()


def _capture():
    """A picture of the game, or None if it could show something else, so that is never sent."""
    from modules.screen.screenshot import screenshotRobloxWindow
    if not _inFront() or not _windowVisible():
        return None
    image = screenshotRobloxWindow()
    return image if _inFront() and _windowVisible() else None


def _pressEsc(kind="key", allowed=None):
    from modules.controls.keyboard import keyboard
    if not focusRoblox() or not keyboard.pagPress("esc", allowed=allowed, kind=kind):
        return False
    time.sleep(TOGGLE_SECONDS)
    return True


def _readText(image, left, top, right, bottom):
    """The letters and digits in a part of a capture, given in fractions of it. Reading all of it can take
    20 seconds, which the menu must not stay open for."""
    from modules.screen.ocr import ocrRead
    width, height = image.size
    rows = ocrRead(image.crop((int(width * left), int(height * top), int(width * right), int(height * bottom))))
    return "".join(character for row in rows for character in row[1][0].lower() if character.isalnum())


def _menuOpen(image):
    """Whether Roblox's menu is open, on any page: it has Leave and Respawn at the bottom left."""
    text = _readText(image, 0, 0.8, 0.35, 1)
    return "respawn" in text and "leave" in text


def _showsPlayers(image):
    """Whether the menu in a capture is on the People page."""
    try:
        return "inthisserver" in _readText(image, 0.2, 0.1, 0.85, 0.7)
    except Exception:
        terminal.exception("Could not read the player list capture")
        return False


def _closeMenu():
    """Press Esc, and again if the menu is still there, such as after an Esc that only left a text box.
    False if it could not be confirmed closed."""
    # "cleanup" also goes through on the virtual display after Stop. A pause still holds it back.
    for _ in range(2):
        if not _pressEsc("cleanup"):
            return False
        image = _capture()
        if image is None:
            return False
        if not _menuOpen(image):
            return True
    return False


def capturePlayerList(allowed=None):
    """Returns (message, images). No images means the message says why.
    allowed() is asked right before the first key press."""
    from modules.misc import appManager

    if not appManager.isAppOpen("roblox"):
        return "Roblox isn't open, so there is no player list to show.", []
    with _lock:
        if not focusRoblox():
            return "Could not bring Roblox to the front, so no keys were pressed.", []
        if not _windowVisible():
            return "Roblox's window isn't visible, so no keys were pressed and nothing was sent.", []
        before = _capture()
        if before is None:
            return "Roblox was not in front, so no keys were pressed and nothing was sent.", []
        if _menuOpen(before): # someone opened it: leave it as it is
            if _showsPlayers(before):
                return "Player list", [before]
            return "Roblox's menu is already open on another page, so no keys were pressed.", []
        if not _pressEsc(allowed=allowed):
            if allowed and not allowed():
                return "The macro started or stopped something before a key was pressed. Use /players again.", []
            return "Could not press Esc in Roblox, so nothing was changed.", []
        try:
            after = _capture()
        finally:
            try:
                restored = _closeMenu()
            except Exception:
                terminal.exception("Could not close the Roblox menu")
                restored = False
    stuck = "" if restored else " Could not confirm that Roblox's menu closed; press Esc in the game if it is open."
    if after is None:
        return "Roblox left the front or its window was hidden while the picture was being taken, so nothing was sent." + stuck, []
    message = "Player list" if _showsPlayers(after) else "Could not confirm that this picture has the player list."
    return message + stuck, [after]
