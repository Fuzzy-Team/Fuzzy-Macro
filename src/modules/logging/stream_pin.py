from multiprocessing.managers import SyncManager
from threading import Lock


class StreamPin:
    """One delivery receipt in the app's manager, so a bot restart can't lose it.

    The webhook worker and bot can finish in either order. Compare and publish
    inside the manager so a late response can't overwrite a newer start.
    """
    def __init__(self):
        self._lock = Lock()
        self._generation = 0
        self._receipt = None

    def reset(self):
        with self._lock:
            self._generation += 1
            self._receipt = None
            return self._generation

    def confirm(self, generation, channel_id, message_id):
        for value in (channel_id, message_id):
            text = str(value)
            if not (text.isascii() and text.isdigit() and len(text) <= 20 and 0 < int(text) < 2**64):
                return
        with self._lock:
            if generation == self._generation:
                self._receipt = (generation, int(channel_id), int(message_id))

    def pending(self):
        with self._lock:
            return self._receipt

    def finish(self, receipt):
        with self._lock:
            if self._receipt == receipt:
                self._receipt = None


def register_stream_pin():
    SyncManager.register("StreamPin", StreamPin)
