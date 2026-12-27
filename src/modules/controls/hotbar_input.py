from modules.misc import appManager


def player_in_front():
    try:
        return bool(appManager.robloxInFront())
    except Exception:
        return None


class HotbarInput:
    def __init__(self):
        self.chat = False

    def key(self, name):
        if name in ("/", "Enter", "Escape") and player_in_front():
            self.chat = name == "/"

    def waiting_for(self):
        focused = player_in_front()
        if focused is None:
            return "Cannot check the front window. Check window permissions and try again."
        if not focused:
            return "Bring Roblox to the front to resume hotbar presses."
        if self.chat:
            return "Waiting for chat to close. Press Enter or Escape in Roblox."
        return None
