"""Bounded, opt-in local measurements. Never retain pixels or free-form text."""
import collections
import functools
import json
import os
import queue
import threading
import time

DURATION_SECONDS = 300
MAX_SAMPLES = 300
_lock = threading.Lock()
_lifecycle = threading.Lock()
_samples = collections.deque(maxlen=MAX_SAMPLES)
_captures = collections.deque(maxlen=MAX_SAMPLES)
_stop = threading.Event()
_worker = None
_capture_deadline = None
_capture_queue = None
_next_capture = 0.0
_started = 0.0
_started_wall = 0.0
_session_id = 0.0
_armed_session = None
_armed_at = 0.0
_trace_enabled = False
_failed = False


def configure_capture(deadline, captures):
    """Share the explicit session deadline and bounded queue with capture processes."""
    global _capture_deadline, _capture_queue, _next_capture
    _capture_deadline, _capture_queue = deadline, captures
    _next_capture = 0.0


def trace_capture(function):
    @functools.wraps(function)
    def capture(*args, **kwargs):
        if _capture_deadline is None or not _capture_deadline.value:
            return function(*args, **kwargs)
        started = time.monotonic()
        deadline = _capture_deadline.value
        if not deadline:
            return function(*args, **kwargs)
        started_wall = time.time()
        global _next_capture, _armed_session, _armed_at
        if deadline != _armed_session:
            # A spawned process has its own monotonic origin, so the session budget starts
            # from this process's own clock rather than from an absolute shared deadline.
            _armed_session = deadline
            _armed_at = started
        with _lock:
            sampled = started - _armed_at < DURATION_SECONDS and started >= _next_capture
            if sampled:
                _next_capture = started + 1
        if not sampled:
            return function(*args, **kwargs)
        record = {'session': deadline, 'at_wall': started_wall, 'api': function.__name__,
                  'backend': 'pillow' if function.__globals__.get('usePillow') else 'mss',
                  'ok': False, 'width': None, 'height': None}
        try:
            result = function(*args, **kwargs)
            if hasattr(result, 'shape'):
                record['height'], record['width'] = map(int, result.shape[:2])
            else:
                record['width'], record['height'] = map(int, result.size)
            record['ok'] = True
            return result
        finally:
            record['duration_ms'] = round((time.monotonic() - started) * 1000, 3)
            try:
                if _capture_deadline.value == deadline:
                    _capture_queue.put_nowait(record)
            except (queue.Full, OSError, ValueError, EOFError):
                pass
    return capture


def _drain_captures():
    if _capture_queue is None:
        return
    for _ in range(MAX_SAMPLES):
        try:
            record = _capture_queue.get_nowait()
        except (queue.Empty, OSError, EOFError):
            break
        if record.pop('session') == _session_id:
            # The stamp is wall clock from another process, so a clock step can move it
            # outside the session; keep the field inside [0, DURATION_SECONDS].
            elapsed = record.pop('at_wall') - _started_wall
            record['elapsed_seconds'] = round(max(0.0, min(elapsed, float(DURATION_SECONDS))), 3)
            _captures.append(record)


def start(trace=False):
    global _worker, _started, _started_wall, _session_id, _trace_enabled, _failed
    import psutil
    with _lifecycle:
        if _worker is not None and _worker.is_alive():
            return False
        if trace and _capture_deadline is None:
            raise RuntimeError('Capture tracing is unavailable until the application has initialized.')
        process = psutil.Process(os.getpid())
        with _lock:
            _samples.clear()
            _captures.clear()
            _started = 0
            _started_wall = 0.0
            _session_id = 0.0
            _drain_captures()
            _started = time.monotonic()
            _started_wall = time.time()
            _session_id = _started_wall + DURATION_SECONDS
            _trace_enabled = bool(trace)
            _failed = False
            if _capture_deadline is not None:
                _capture_deadline.value = _session_id if trace else 0
            _stop.clear()
            _worker = threading.Thread(target=_collect, args=(process,), daemon=True)
            _worker.start()
    return True


def _collect(process):
    global _failed
    known = {process.pid: process}
    try:
        process.cpu_percent()
        deadline = _started + DURATION_SECONDS
        while not _stop.wait(1):
            now = time.monotonic()
            if time.monotonic() >= deadline:
                break
            processes = [process] + process.children(recursive=True)
            cpu, memory = 0.0, 0
            for child in processes:
                try:
                    child = known.setdefault(child.pid, child)
                    cpu += child.cpu_percent()
                    memory += child.memory_info().rss
                except Exception:
                    # A process may exit or deny access between enumeration and measurement.
                    continue
            known = {child.pid: known[child.pid] for child in processes if child.pid in known}
            with _lock:
                if _stop.is_set():
                    break
                _samples.append({'elapsed_seconds': round(now - _started, 3),
                                 'cpu_percent': round(cpu, 3), 'rss_bytes': memory})
                _drain_captures()
    except Exception:
        _failed = True
    finally:
        if _capture_deadline is not None:
            _capture_deadline.value = 0
        with _lock:
            _drain_captures()


def stop():
    with _lifecycle:
        if _capture_deadline is not None:
            _capture_deadline.value = 0
        _stop.set()
        if _worker is not None:
            _worker.join(timeout=2)
    return report()


def clear():
    global _started, _started_wall, _session_id, _trace_enabled, _failed
    stop()
    with _lock:
        _started = 0
        _started_wall = 0.0
        _session_id = 0.0
        _trace_enabled = False
        _failed = False
        _samples.clear()
        _captures.clear()
        _drain_captures()
    return report()


def report():
    with _lock:
        _drain_captures()
        running = bool(_worker and _worker.is_alive())
        return json.dumps({'scope': 'application process and children; RSS may count shared pages; CPU 100% is one core',
                           'limits': {'seconds': DURATION_SECONDS, 'performance_samples': MAX_SAMPLES,
                                      'capture_samples': MAX_SAMPLES, 'capture_interval_seconds_per_process': 1},
                           'running': running, 'collection_failed': _failed,
                           'capture_tracing': bool(running and _trace_enabled),
                           'seconds_remaining': max(0, round(_started + DURATION_SECONDS - time.monotonic())) if running else 0,
                           'samples': list(_samples), 'captures': list(_captures)}, indent=2)
