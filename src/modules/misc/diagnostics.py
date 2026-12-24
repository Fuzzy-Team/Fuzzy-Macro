"""Opt-in performance diagnostics: CPU and memory of the macro's processes, and capture timing.

A session runs in the app (GUI) process for a few minutes and saves one result in the user data
folder. The result holds totals only: no screenshots, paths, names or settings.
"""
import os
import platform
import shutil
import sys
import threading
import time

import psutil

from modules.screen import capture_timing

DURATIONS_MINUTES = (2, 5, 10)
SAMPLE_SECONDS = 2.0
MAX_PROCESS_LABELS = 20
BROWSER_NAMES = ("google chrome", "chrome", "chromium", "msedge", "microsoft edge", "brave", "vivaldi", "opera", "ardia", "arc helper")
BROWSER_LABEL = "window (browser)"
BACKEND_NAMES = {
    "screenshot": "screenshot",
    "screen stream": "screen stream",
    "screencapture": "screencapture",
    "no-banner": "banner-free",
    "pillow": "pillow",
}

_labels = {}  # pid -> what the app started it as
_labelCreated = {}  # pid -> that process's create time, so a reused pid gets a fresh label
_lock = threading.Lock()
_recorder = None


# Process readings, shared with the Discord performance command.

def isPython(process):
    return "python" in process.name().lower()


def readUsage(process):
    """(CPU % of one core since this process's last reading, resident bytes), or None once it has exited.

    The first reading of a process has no earlier one to compare with, so its CPU is 0.
    """
    try:
        return process.cpu_percent(None), process.memory_info().rss
    except psutil.Error:
        return None


def labelProcess(pid, label):
    if pid is None:
        return
    _labels[pid] = label
    try:
        _labelCreated[pid] = psutil.Process(pid).create_time()
    except psutil.Error:
        # Without the start time a later process with the same pid could take this label.
        _labels.pop(pid, None)
        _labelCreated.pop(pid, None)


def _labelFor(process, createTime, fallback):
    label = _labels.get(process.pid, fallback)
    created = _labelCreated.get(process.pid)
    return fallback if created is not None and created != createTime else label


def _describe(process):
    """A label for a child the app didn't name. Only program and script names, never paths."""
    name = process.name()
    lowered = name.lower()
    if lowered.startswith(BROWSER_NAMES) or lowered in ("arc", "arc.exe"):
        return BROWSER_LABEL
    if "python" in lowered:
        try:
            arguments = process.cmdline()[1:]
        except psutil.Error:
            arguments = []
        for argument in arguments:
            if argument.endswith(".py"):
                return os.path.basename(argument.replace("\\", "/"))[:-3].replace("_", " ")
        return "python helper"
    return name[:-4] if lowered.endswith(".exe") else name


# The session.

def resultPath():
    return os.path.join(capture_timing.folder(), "result.json")


def _systemInfo():
    from modules.misc.settingsManager import getMacroVersion
    if sys.platform == "darwin":
        system = f"macOS {platform.mac_ver()[0]}"
    else:
        system = f"{platform.system()} {platform.release()}"
    try:
        from modules.screen.screenData import getScreenData
        screen = getScreenData()
        display = f"{screen['display_type']} {screen['screen_width']}x{screen['screen_height']}"
    except Exception:
        display = "unknown display"
    return {
        "version": str(getMacroVersion()),
        "system": f"{system} {platform.machine()}",
        "cores": psutil.cpu_count() or 1,
        "ram_gb": round(psutil.virtual_memory().total / 1024 ** 3, 1),
        "python": platform.python_version(),
        "display": display,
    }


def _addSample(totals, cpu, memory):
    """Fold one sample into running totals. cpu is None for a process seen for the first time."""
    if cpu is not None:
        totals["cpu_sum"] = totals.get("cpu_sum", 0) + cpu
        totals["cpu_count"] = totals.get("cpu_count", 0) + 1
        totals["cpu_peak"] = max(totals.get("cpu_peak", 0), cpu)
    totals["mem_sum"] = totals.get("mem_sum", 0) + memory
    totals["mem_count"] = totals.get("mem_count", 0) + 1
    totals["mem_peak"] = max(totals.get("mem_peak", 0), memory)


class _Recorder:
    def __init__(self, minutes, capture, rootPid):
        self.id = str(int(time.time() * 1000))
        self.seconds = minutes * 60
        self.root = psutil.Process(rootPid)
        self.seen = {}  # (pid, create time) -> (Process kept for its CPU reading, fallback label)
        self.stopped = threading.Event()
        self.reason = "time limit"
        self.started = time.time()
        self.result = {
            "state": "recording",
            "ended": None,
            "started": self.started,
            "seconds": 0,
            "planned": self.seconds,
            "capture_on": capture,
            "session": self.id,
            "system": _systemInfo(),
            "samples": 0,
            "computer": {},
            "total": {},
            "processes": {},
            "capture": {},
        }
        os.makedirs(capture_timing.partsFolder(), exist_ok=True)
        capture_timing.writeJson(resultPath(), self.result)
        capture_timing.writeJson(capture_timing.controlPath(),
                                 {"id": self.id, "capture": capture, "deadline": self.started + self.seconds})
        psutil.cpu_percent(None)
        self.sample()
        self.thread = threading.Thread(target=self.run, name="diagnostics", daemon=True)
        self.thread.start()

    def sample(self):
        try:
            processes = [self.root] + self.root.children(recursive=True)
        except psutil.Error:
            return
        cores = self.result["system"]["cores"]
        labels = {}  # label -> [cpu or None, memory], summed over processes that share it
        for found in processes:
            try:
                key = (found.pid, found.create_time())
                known = key in self.seen
                if not known:
                    self.seen[key] = (found, "app" if found.pid == self.root.pid else _describe(found))
                process, fallback = self.seen[key]
            except psutil.Error:
                continue
            usage = readUsage(process)
            if usage is None:
                continue
            label = _labelFor(process, key[1], fallback)
            if label not in labels and label not in self.result["processes"] and len(self.result["processes"]) + len(labels) >= MAX_PROCESS_LABELS:
                label = "other"
            entry = labels.setdefault(label, [None, 0])
            if known:
                entry[0] = (entry[0] or 0) + usage[0] / cores
            entry[1] += usage[1]

        for label, (cpu, memory) in labels.items():
            _addSample(self.result["processes"].setdefault(label, {}), cpu, memory)
        first = self.result["samples"] == 0
        cpus = [cpu for cpu, _ in labels.values() if cpu is not None]
        _addSample(self.result["total"], None if first else sum(cpus), sum(memory for _, memory in labels.values()))
        if not first:
            ram = psutil.virtual_memory()
            _addSample(self.result["computer"], psutil.cpu_percent(None), ram.total - ram.available)
        self.result["samples"] += 1
        self.result["seconds"] = min(time.time() - self.started, self.seconds)

    def run(self):
        deadline = time.monotonic() + self.seconds
        try:
            while not self.stopped.wait(max(0, min(SAMPLE_SECONDS, deadline - time.monotonic()))):
                self.sample()
                # the wall clock also ends a session the computer slept through
                if time.monotonic() >= deadline or time.time() >= self.started + self.seconds:
                    break
                try:
                    capture_timing.writeJson(resultPath(), self.result)
                except OSError:
                    pass  # only the copy kept in case of a crash; the next sample writes it again
        except Exception as error:
            self.reason = f"error ({type(error).__name__})"
            print(f"Performance diagnostics stopped: {error!r}")
        finally:
            self.finish()

    def finish(self):
        self.result["seconds"] = min(time.time() - self.started, self.seconds)
        _removeControl()
        if self.result["capture_on"]:
            # let every process write its last capture totals
            time.sleep(capture_timing.FLUSH_SECONDS * 2 + 0.2)
        _finishResult(self.result, self.reason)


def _removeControl():
    path = capture_timing.controlPath()
    try:
        capture_timing.retryWhileOpen(os.remove, path)
    except FileNotFoundError:
        pass  # nothing is timing captures, so there is nothing to mark as ended
    except OSError:
        # If Windows won't delete the file, replace it with an ended marker so capture processes
        # stop timing now rather than waiting for the original deadline.
        try:
            capture_timing.writeJson(path, {"id": "", "capture": False, "deadline": 0})
        except OSError:
            pass  # capture processes still stop on their own at the session's deadline


def _mergeCaptureParts(result):
    parts = capture_timing.partsFolder()
    try:
        names = os.listdir(parts)
    except OSError:
        names = []
    for name in names:
        if name.startswith(f"{result.get('session')}-") and name.endswith(".json"):
            for backend, stats in (capture_timing.readJson(os.path.join(parts, name)) or {}).items():
                capture_timing.addStats(result["capture"].setdefault(backend, {}), stats)


def _finishResult(result, reason):
    parts = capture_timing.partsFolder()
    _mergeCaptureParts(result)
    result["state"] = "finished"
    result["ended"] = reason
    try:
        capture_timing.writeJson(resultPath(), result)
    except OSError as error:
        print(f"Could not save the diagnostics result: {error}")
        return
    shutil.rmtree(parts, ignore_errors=True)


def isRunning():
    return _recorder is not None and _recorder.thread.is_alive()


def start(minutes, capture=False, rootPid=None):
    """Start a session of one of DURATIONS_MINUTES, replacing the saved result. False if one is running."""
    global _recorder
    minutes = min(max(int(minutes), 1), max(DURATIONS_MINUTES))
    with _lock:
        if isRunning():
            return False
        _recorder = _Recorder(minutes, bool(capture), rootPid or os.getpid())
        return True


def stop(reason="stopped by user", wait=False):
    recorder = _recorder
    if recorder is None or not recorder.thread.is_alive():
        return
    if not recorder.stopped.is_set():
        recorder.reason = reason
        recorder.stopped.set()
    if wait:
        recorder.thread.join(timeout=5)


def _removeTemporaryFiles():
    folder = capture_timing.folder()
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.startswith(("result.json.", "session.json.")) and name.endswith(".tmp"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass  # a leftover temporary file does no harm, and the next launch tries again


def recover():
    """Close off a session the app never finished, for example after it was force quit."""
    if isRunning():
        return
    _removeControl()
    _removeTemporaryFiles()
    result = capture_timing.readJson(resultPath())
    if result and result.get("state") == "recording":
        _finishResult(result, "app closed unexpectedly")
    else:
        shutil.rmtree(capture_timing.partsFolder(), ignore_errors=True)


def clear():
    """Delete the saved result. A running session has to be stopped first."""
    with _lock:
        if isRunning():
            return False
        folder = capture_timing.folder()
        shutil.rmtree(folder, ignore_errors=True)
        return not os.path.exists(folder)


def status():
    running = isRunning()
    result = capture_timing.readJson(resultPath())
    return {
        "running": running,
        "finishing": running and _recorder.stopped.is_set(),
        "remaining": max(0, int(_recorder.started + _recorder.seconds - time.time())) if running else 0,
        "report": "" if running or not result else report(result),
    }


def savedReport():
    """The saved result as text, or "" when there is none. A running session gives what it has so far."""
    result = capture_timing.readJson(resultPath())
    if not result:
        return ""
    if result.get("state") == "recording" and result.get("capture_on"):
        _mergeCaptureParts(result)
    return report(result)


def _clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _usageLine(name, totals, samples):
    megabytes = 1024 ** 2
    cpu = "-"
    if totals.get("cpu_count"):
        cpu = f"{totals['cpu_sum'] / totals['cpu_count']:.1f} / {totals['cpu_peak']:.1f}"
    memory = f"{totals['mem_sum'] / totals['mem_count'] / megabytes:.0f} / {totals['mem_peak'] / megabytes:.0f}"
    seen = ""
    if totals["mem_count"] < samples * 0.9:
        seen = f" (ran {totals['mem_count'] / samples:.0%} of the time)"
    return f"- {name}: CPU {cpu}, MB {memory}{seen}"


def _captureLine(name, stats, minutes):
    failures = stats.get("failures", {})
    failed = sum(failures.values())
    line = f"- {name}: {stats['count']} ({stats['count'] / minutes:.0f}/min), {failed} failed"
    if failures:
        line += " (" + ", ".join(f"{error} {count}" for error, count in sorted(failures.items())) + ")"
    if stats["count"] > failed:
        median, slow = (capture_timing.percentile(stats, fraction) for fraction in (0.5, 0.95))
        line += f", ms {median:.1f} / {slow:.1f} / {stats['max_ms']:.1f}"
    return line


def report(result):
    """A summary short enough to paste into a support post."""
    info = result["system"]
    ended = result["ended"] or "still recording"
    lines = [
        f"Fuzzy Macro {info['version']} performance diagnostics",
        f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(result['started']))}, ran {_clock(result['seconds'])} "
        f"of {_clock(result['planned'])}, ended: {ended}",
        f"{info['system']}, {info['cores']} cores, {info['ram_gb']} GB RAM, Python {info['python']}, {info['display']}",
        "",
        "CPU is % of the whole computer, memory is MB. Values are average / peak.",
    ]
    samples = result["samples"]
    if result["computer"]:
        lines.append(_usageLine("whole computer", result["computer"], result["computer"]["mem_count"]))
    if result["total"]:
        lines.append(_usageLine("all of Fuzzy", result["total"], samples))
    processes = result["processes"]
    for name, totals in sorted(processes.items(), key=lambda item: -item[1].get("mem_sum", 0)):
        lines.append(_usageLine(name, totals, samples))
    if "macro" not in processes:
        lines.append("The macro was not running.")
    if BROWSER_LABEL not in processes:
        lines.append("The app window is not included (no browser process started by Fuzzy).")

    lines.append("")
    if not result["capture_on"]:
        lines.append("Screen captures: not recorded")
        return "\n".join(lines)
    total = {}
    for stats in result["capture"].values():
        capture_timing.addStats(total, stats)
    if not total.get("count"):
        lines.append("Screen captures: none")
        return "\n".join(lines)
    minutes = max(result["seconds"], 1) / 60
    lines.append("Screen captures. ms is median / 95th percentile / slowest.")
    lines.append(_captureLine("all", total, minutes))
    if len(result["capture"]) > 1:
        for backend, stats in sorted(result["capture"].items()):
            lines.append(_captureLine(BACKEND_NAMES.get(backend, backend), stats, minutes))
    return "\n".join(lines)
