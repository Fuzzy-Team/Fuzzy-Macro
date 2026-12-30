"""Read text with Apple Vision in a process of its own.

A Vision call can hang and never return, and nothing can cancel it. The macro then moves its text
reading here, where a hung call can be ended by killing the process.
"""
import os
import pickle
import subprocess
import sys
import threading
import time

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_with_limit(func, seconds):
    """Return (True, func()) or, if it takes longer than `seconds`, (False, None). The call itself can't be stopped."""
    outcome = {}

    def run():
        try:
            outcome["result"] = func()
        except Exception as error:
            outcome["error"] = error

    worker = threading.Thread(target=run, name="VisionRead", daemon=True)
    worker.start()
    worker.join(seconds)
    if "error" in outcome:
        raise outcome["error"]
    return "result" in outcome, outcome.get("result")


class VisionProcess:
    # Vision can take most of a minute to load its text model.
    READ_TIMEOUT = 60
    # Both tries together. ocr.py's lock wait has to outlast this plus the read that hung first.
    TOTAL_TIMEOUT = 90

    def __init__(self):
        self.process = None

    def _start(self):
        self.process = subprocess.Popen(
            [sys.executable, "-c", f"from {__name__} import serve; serve()"],
            cwd=SRC, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )

    @staticmethod
    def _exchange(process, request):
        # Takes the process, because a try that timed out can still be running once self.process is the next one.
        pickle.dump(request, process.stdin)
        process.stdin.flush()
        return pickle.load(process.stdout)

    def read(self, img, options):
        """Return what ocrmac read. Raises TimeoutError if a new process can't read it either."""
        deadline = time.monotonic() + self.TOTAL_TIMEOUT
        for _ in range(2):
            if self.process is None:
                self._start()
            process = self.process
            limit = min(self.READ_TIMEOUT, deadline - time.monotonic())
            try:
                finished, result = run_with_limit(lambda process=process: self._exchange(process, (img, options)), limit)
            except (OSError, EOFError, pickle.UnpicklingError):
                finished = False
            if finished:
                return result
            self.close()
        raise TimeoutError("Apple Vision did not answer in a new process")

    def close(self):
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process = None


def serve():
    """Answer reads until the macro closes the pipe, which also happens when it exits."""
    import signal
    # Anything printed must not end up between the answers.
    answers = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    # The macro ends this process, not a Ctrl+C in its terminal.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # Ends this process if Vision hangs, while loading or reading, after the macro that would have killed it is gone.
    signal.alarm(VisionProcess.READ_TIMEOUT + 10)
    from ocrmac import ocrmac
    signal.alarm(0)
    while True:
        try:
            img, options = pickle.load(sys.stdin.buffer)
        except EOFError:
            return
        signal.alarm(VisionProcess.READ_TIMEOUT + 10)
        try:
            result = [(str(text), float(confidence), tuple(box))
                      for text, confidence, box in ocrmac.OCR(img, **options).recognize(px=True)]
        except Exception:
            result = None
        signal.alarm(0)
        pickle.dump(result, answers)
        answers.flush()
