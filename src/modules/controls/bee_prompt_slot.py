import threading
from multiprocessing.managers import SyncManager, ValueProxy


class BeePromptSlot:
    """The Auto Gifted Basic Bee tool's question and how it stands, as "<state>:<number>".
    Only manager threads hold this lock, so killing a client cannot strand it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._value = ""

    def get(self):
        with self._lock:
            return self._value

    def set(self, value):
        with self._lock:
            self._value = value

    value = property(get, set)

    def move(self, prompt_id, states, to):
        """Move question prompt_id to state `to` only if it is in one of `states`. Returns whether it did."""
        with self._lock:
            if self._value not in [f"{state}:{prompt_id}" for state in states]:
                return False
            self._value = f"{to}:{prompt_id}"
            return True


class BeePromptSlotProxy(ValueProxy):
    _exposed_ = ValueProxy._exposed_ + ("move",)

    def move(self, prompt_id, states, to):
        return self._callmethod("move", (prompt_id, states, to))


def register_bee_prompt_slot():
    SyncManager.register("BeePromptSlot", BeePromptSlot, BeePromptSlotProxy)
