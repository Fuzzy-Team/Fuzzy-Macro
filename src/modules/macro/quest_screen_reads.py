import queue
import threading
import time


class QuestScreenReads:
    """Reads the quest screens on a background thread while the menu is still being scanned, so
    the text is ready by the time findQuest asks for it. Each screen is read once, however many
    quest givers look at it. A screen nobody has started reading is read by whoever asks first."""

    def __init__(self, read):
        self._read = read
        self._lock = threading.Lock()
        # id(screen) -> slot. The slot holds the screen, so its id can't be reused while it is here.
        self._slots = {}
        self._pending = queue.Queue()
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._readAhead, daemon=True)
        self._thread.start()

    def add(self, screen):
        """Queue a screen for the background thread."""
        slot = {"screen": screen, "state": "queued", "done": threading.Event(), "result": None, "error": None}
        with self._lock:
            self._slots[id(screen)] = slot
        self._pending.put(slot)

    def stop(self):
        """End the read-ahead. A read already under way finishes; the screens not yet started are
        read when somebody asks for them."""
        self._stopped.set()
        self._pending.put(None)

    def get(self, screen):
        """The text read from a screen that was added, or None for any other screen."""
        with self._lock:
            slot = self._slots.get(id(screen))
        if slot is None or slot["screen"] is not screen:
            return None
        if not self._run(slot):
            waitStart = time.time()  # TIMING: temporary
            slot["done"].wait()
            waited = time.time() - waitStart  # TIMING: temporary
            if waited > 0.1:  # TIMING: temporary
                print(f"[timing] quest screen read: waited {waited:.1f}s for the background read")  # TIMING: temporary
        if slot["error"] is not None:
            raise slot["error"]
        return slot["result"]

    def _readAhead(self):
        while not self._stopped.is_set():
            slot = self._pending.get()
            if slot is None or self._stopped.is_set():
                return
            self._run(slot)

    def _run(self, slot):
        """Read the slot's screen unless it is already being read or done. Returns whether it did."""
        with self._lock:
            if slot["state"] != "queued":
                return False
            slot["state"] = "running"
        try:
            slot["result"] = self._read(slot["screen"])
        except BaseException as error:  # handed to whoever asks, so a stop request isn't lost on this thread
            slot["error"] = error
        slot["done"].set()
        return True
