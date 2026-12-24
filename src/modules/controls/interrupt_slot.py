import threading
from multiprocessing.managers import SyncManager, ValueProxy

from modules.controls.sleep import INTERRUPT_NONE


class InterruptSlot:
    """Only manager threads hold this lock, so killing a client cannot strand it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._action = INTERRUPT_NONE

    def get(self):
        with self._lock:
            return self._action

    def set(self, action):
        with self._lock:
            self._action = action

    def take(self, expected=None):
        with self._lock:
            if expected is not None and self._action != expected:
                return INTERRUPT_NONE
            action = self._action
            self._action = INTERRUPT_NONE
            return action


class InterruptSlotProxy(ValueProxy):
    _exposed_ = ValueProxy._exposed_ + ("take",)

    def take(self, expected=None):
        return self._callmethod("take", (expected,))


def register_interrupt_slot():
    SyncManager.register("InterruptSlot", InterruptSlot, InterruptSlotProxy)
