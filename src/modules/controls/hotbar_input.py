from modules.misc import appManager


def player_in_front():
    try:
        return bool(appManager.robloxInFront())
    except Exception:
        return False


class HotbarInput:
    def __init__(self):
        self.chat = False

    def key(self, name):
        if name in ("/", "Enter", "Escape") and player_in_front():
            self.chat = name == "/"

    def waiting_for(self):
        if not player_in_front():
            return "Bring Roblox to the front to resume hotbar presses."
        if self.chat:
            return "Waiting for chat to close. Press Enter or Escape in Roblox."
        return None


def press_options(settings, slot):
    def number(key, default, low, high):
        try:
            value = int(settings.get(f"hotbar_buff_tool_slot{slot}_{key}", default))
        except (ValueError, TypeError, OverflowError):
            return default
        return min(high, max(low, value))

    return number("presses", 2, 1, 10), number("gap_ms", 400, 50, 5000) / 1000
