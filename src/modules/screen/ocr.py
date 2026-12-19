from modules.controls.sleep import InterruptRequested, hang_exit, heartbeat, hang_watchdog_started
from modules.screen.screenshot import mssScreenshot, mw, mh
import numpy as np
import platform
import sys  # TIMING: temporary
import threading
import time

_timingLock = threading.Lock()  # TIMING: temporary
_timingInFlight = 0  # TIMING: temporary
ocrLib = None
ocrmac = None
easyocrReader = None
visionLevel = None
useLangPref = False
_ocrDispatch = None
_engineLoaded = False
_engineLoadLock = threading.Lock()
mac_version = tuple(int(part) for part in platform.mac_ver()[0].split(".")[:2] if part.isdigit())


def loadOcrEngine():
    """Load the OCR backend on the first read instead of at import.

    Every macro module imports this module, but only a few tasks read text.
    Loading ocrmac/Vision (or the ONNX text models, or easyocr) and running the
    startup Vision probe here keeps those frameworks out of the macro's import path.
    """
    global ocrLib, ocrmac, easyocrReader, visionLevel, useLangPref, _ocrDispatch, _engineLoaded
    if _engineLoaded:
        return
    with _engineLoadLock:
        if _engineLoaded:
            return
        lib = None
        # Apple Vision OCR is used on Big Sur and newer.  Do not load ocrmac on
        # Catalina: recent transitive Core ML wheels can be compiled for a newer macOS
        # and emit noisy dyld errors before the fallback OCR is selected.
        # Python 3.8 from python.org (used on Intel Macs) reports every macOS 11+ as 10.16.
        if len(mac_version) >= 2 and mac_version >= (10, 16):
            try:
                from ocrmac import ocrmac as ocrmacModule #see if ocr mac is installed
                ocrmac = ocrmacModule
                lib = "ocrmac"
            except:
                pass

        # Windows and older Intel Macs read text with the ONNX text models, downloading them on
        # first use. easyocr is used until the installer has set up onnxruntime.
        if lib is None:
            from modules.misc.modelManager import onnx_text_reading
            if onnx_text_reading():
                from modules.screen import onnx_ocr
                try:
                    onnx_ocr.load()
                    lib = "onnx"
                    print("Text reading: ONNX models")
                except ImportError as e:
                    # onnxruntime is installed but its DLLs can't load (no Visual C++ runtime)
                    print(f"Text reading: onnxruntime could not load ({e}); using easyocr")

        if lib is None:
            try:
                import skimage.io  # noqa: F401
            except ImportError:
                # easyocr imports skimage.io only to read image files, and the macro passes it arrays.
                # scikit-image isn't installed below macOS 10.15 (its wheels bundle a libomp that
                # needs 10.15), so give easyocr a stand-in.
                import sys
                import types
                from PIL import Image
                skimageStub = types.ModuleType("skimage")
                skimageStub.io = types.ModuleType("skimage.io")
                skimageStub.io.imread = lambda path: np.asarray(Image.open(path))
                sys.modules["skimage"] = skimageStub
                sys.modules["skimage.io"] = skimageStub.io
            import easyocr
            import functools
            import ssl
            try:
                # older Python installs may lack system CA certificates; verify with certifi's instead
                import certifi
                ssl._create_default_https_context = functools.partial(ssl.create_default_context, cafile=certifi.where())
            except ImportError:
                pass
            print("Imported easyocr")
            # torch's quantized LSTM crashes with an illegal instruction on CPUs without AVX (emulated or old x86)
            import torch
            capability = getattr(getattr(torch.backends, "cpu", None), "get_cpu_capability", lambda: "")()
            easyocrReader = easyocr.Reader(['en'], quantize=capability != "NO AVX")
            lib = "easyocr"

        ocrLib = lib
        # Vision's language preference API (supportedRecognitionLanguages) needs macOS 12
        useLangPref = mac_version >= (12, 0)
        if lib == "ocrmac":
            visionLevel = "accurate" if probeVision() else "fast"
            print(f"Text reading: Vision {visionLevel} mode")
            _ocrDispatch = lockedOcrMac
        elif lib == "onnx":
            visionLevel = "accurate"
            _ocrDispatch = ocrOnnx
        else:
            visionLevel = "accurate"
            _ocrDispatch = ocrEasy
        _engineLoaded = True


def paddleBounding(b):
    #convert all values to int and unpack
    x1,y1,x2,y2 = [int(x) for x in b]
    return ([x1,y1],[x2,y1],[x2,y2],[x1,y2])

# The self-test runs on a daemon thread so the WAIT is bounded: worker.join waits at most this
# many seconds. In the macro process a probe that does not finish falls back to fast mode; the
# Vision call itself is not cancelled and may keep running, so the next fast read can start a
# second Vision call while the abandoned accurate one is still inside Vision. Whether Vision
# serialises them is unverified; see probeVision. Without the hang watchdog a timeout raises
# instead, so a report process fails the read. The worker that timed out there is remembered, and
# while it is still running every read in that process fails at once: probeVision before starting
# a thread, lockedOcrMac before and after taking the lock. A read that arrives during that probe's
# 120 s wait blocks on _engineLoadLock or ocrLock until it ends, then fails (see _abandonedProbe).
# A first accurate read after a reboot measured 47 s on one Mac.
VISION_PROBE_TIMEOUT = 120

# The worker abandoned by a timed-out probe in a process without the hang watchdog, if any. Only
# that path sets it; a read clears it once it has finished, and only if the reference is still that
# worker, so a clear cannot erase a newer one. No lock guards it. The worker never takes ocrLock
# and is a daemon, so it holds no lock and cannot keep the interpreter alive. The macro process
# never sets it, so its reads stay exactly as before.
_abandonedProbe = None

def _refuseAbandonedProbe():
    """Refuse a read while the worker a timed-out probe abandoned in this process is still running.

    That worker's wait was bounded but its Vision call was not, so it can still be inside Vision
    when the read that started it returns; another Vision call now would run two at once, and this
    process has no hang watchdog to end a read that Vision queues behind the wedged one. Raises a
    RuntimeError of the same type as probeVision's timeout, with its own text, and clears the
    reference once that worker has finished so reads work again. Only a process without the hang
    watchdog ever sets it, so the macro process never raises here.
    """
    global _abandonedProbe
    worker = _abandonedProbe
    if worker is None:
        return
    if worker.is_alive():
        raise RuntimeError(
            "An earlier Apple Vision self-test is still running (it did not finish in "
            f"{VISION_PROBE_TIMEOUT} seconds)"
        )
    # Clear only the worker just checked: a probe may have set a new one while this read ran.
    if _abandonedProbe is worker:
        _abandonedProbe = None

def probeVision():
    """Run accurateVisionWorks and wait at most VISION_PROBE_TIMEOUT seconds for it.

    The wait is bounded, not the Vision call: a probe that did not finish is abandoned on its
    daemon thread and may keep running. In the macro process, where the hang watchdog was started,
    a timeout falls back to fast mode, the same outcome as a probe that returns a failed read.
    In a process without that watchdog (the GUI or the Discord bot) it raises instead: a fallback
    there would start a second Vision call that nothing could bound if Vision queues it behind the
    wedged one. What the callers do with that exception differs: the GUI Stop report (final.py)
    and the Discord /session report catch it and continue with the saved buff values;
    /hourlyreport has no saved-value fallback, so hourly.py lets it reach the command handler in
    discordBot.py, which replies with an error after the wait. While that abandoned worker is
    still running, a further probe fails at once, and so does any read through lockedOcrMac,
    instead of starting another Vision call; a read that arrives during that probe's 120 s wait
    blocks on _engineLoadLock (or on ocrLock with a loaded engine) until it ends.

    Where Vision is the engine, the probe runs on the first OCR read of the process. During a
    rejoin that read can be the join-error check or the home-screen check; the reported crash came
    from the home-screen check. A hang there exited the macro, and the GUI restarted it, repeating
    the cycle up to five automatic restarts in a row before app.py stops restarting it.

    The worker is a daemon, so it cannot block interpreter exit, and it never takes ocrLock. It
    holds no shared OCR object either: each read builds its own ocrmac.OCR, so Python does not
    serialise the next fast read behind the abandoned call. Vision itself may: the fallback starts
    a second Vision call while the first is still inside Vision, which is exactly the overlap the
    old stuck-probe guard refused, so two Vision calls can be in flight at once on this path.
    Whether Vision queues the fast call behind the wedged one is unverified. If it does, the fast
    read blocks inside Vision, and only the 180 s hang watchdog, not this function, ends the
    process; that watchdog exists only in the macro process.
    """
    global _abandonedProbe
    _refuseAbandonedProbe()
    outcome = {}
    def runProbe():
        try:
            outcome["result"] = accurateVisionWorks()
        except Exception as exc:
            # accurateVisionWorks re-raises InterruptRequested itself and the probe body calls
            # nothing else that raises it. Carrying an exception back still covers a failure before
            # accurateVisionWorks's own try, such as the PIL image and font setup.
            outcome["error"] = exc
    # The join below is bounded by VISION_PROBE_TIMEOUT. On the main thread this pushes the hang
    # watchdog's deadline out to cover that wait; on any other thread it does nothing.
    heartbeat()
    worker = threading.Thread(target=runProbe, name="VisionSelfTest", daemon=True)
    worker.start()
    worker.join(VISION_PROBE_TIMEOUT)
    if worker.is_alive():
        reason = f"Apple Vision self-test did not finish in {VISION_PROBE_TIMEOUT} seconds"
        if not hang_watchdog_started():
            # A fallback here would start a second Vision call, and this process has no watchdog
            # to end the read if Vision queues it behind the abandoned one. Fail the read after
            # the bounded wait instead: the GUI Stop report and Discord /session keep their saved
            # values, and /hourlyreport replies with an error. Remember the worker so a further
            # read fails at once while it is still alive.
            _abandonedProbe = worker
            raise RuntimeError(reason)
        print(reason + "; using Vision fast mode")
        return False
    if "error" in outcome:
        raise outcome["error"]
    if "result" not in outcome:
        raise RuntimeError("Vision self-test ended without a result")
    return outcome["result"]

def accurateVisionWorks():
    """On some Macs Vision's accurate mode fails (a Neural Engine error) and ocrmac hides it by
    returning no text, so every read comes back empty. Fast mode still works there."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (240, 80), "white")
    ImageDraw.Draw(img).text((10, 10), "Claim Hive", fill="black", font=ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 40))
    try:
        return bool(ocrmac.OCR(img, recognition_level="accurate").recognize())
    except InterruptRequested:
        raise
    except Exception:
        return False

def readVision(img):
    try:
        if useLangPref:
            return ocrmac.OCR(img,language_preference=['en-US'],recognition_level=visionLevel).recognize(px=True)
        return ocrmac.OCR(img,recognition_level=visionLevel).recognize(px=True)
    except InterruptRequested:
        raise
    except Exception:
        return None

lastVisionCheck = float("-inf")

def ocrMac_(img):
    global visionLevel, lastVisionCheck
    result = readVision(img)
    if result is None and visionLevel == "accurate":
        visionLevel = "fast"
        print("Text reading: Vision accurate mode stopped working, switched to fast mode")
        result = readVision(img)
    # Accurate mode can start failing minutes into a run, after the check at load passed. Empty reads
    # are normal when no text is on screen, so test it again on an empty read, at most once per 5
    # seconds after a probe that returns. A probe that raises does not stamp lastVisionCheck.
    if not result and visionLevel == "accurate" and time.monotonic() - lastVisionCheck > 5:
        works = probeVision()
        lastVisionCheck = time.monotonic()
        if not works:
            visionLevel = "fast"
            print("Text reading: Vision accurate mode stopped working, switched to fast mode")
            result = readVision(img)
    if result is None:
        return None
    #convert it to the paddleocr format used across the macro
    #[ ([x1,y1],[x2,y1],[x2,y2],[x1,y2]), (text, confidence) ]
    return [ [paddleBounding(x[2]),(x[0],x[1]) ] for x in result]

def ocrOnnx(img):
    from modules.screen import onnx_ocr
    return [[box, (text, confidence)] for box, text, confidence in onnx_ocr.readText(img)]

def ocrEasy(img):
    img = np.asarray(img)
    result = easyocrReader.readtext(img)
    return [[(x[0]), (x[1], x[2])] for x in result]

#read the blue notification text in the bottom right of the screen
def readBlueText():
    cap = mssScreenshot(mw*3//4, mh//3*2, mw//4,mh//3)
    result = ocrFunc(cap)
    try:
        result = sorted(result, key = lambda x: (min(point[1] for point in x[0]), min(point[0] for point in x[0])))
        out = ''.join([x[1][0] for x in result])
    except:
        out = ""
    return out

#accept pillow img
def ocrRead(img):
    out = ocrFunc(img)
    if out is None:
        return [[[""],["",0]]]
    return out

ocrLock = threading.Lock()

def lockedOcrMac(img):
    """Within one process, Vision is called from one thread at a time while the engine is accurate,
    and can hang from any thread; the GUI, the Discord bot and the macro process each have their
    own lock. A read is refused at once while a worker abandoned by a timed-out probe in this
    process is still running, before waiting for the lock and again once it holds it (see
    _abandonedProbe); only a process without the hang watchdog ever sets that, so the macro process
    never raises here. After a probe timeout in the macro process an abandoned accurate call may
    still be inside Vision when the first fast read starts, so that read can be the second Vision
    call in flight; see probeVision. If a call never returns, the next read gives up waiting after
    VISION_PROBE_TIMEOUT plus a margin and calls hang_exit (controls/sleep.py), which exits the
    process only where the hang watchdog was started; where it was not, the read waits for the
    lock with no timeout."""
    _refuseAbandonedProbe()
    # This wait is longer than VISION_PROBE_TIMEOUT, the longest a probe's join can last.
    lockWait = VISION_PROBE_TIMEOUT + 30
    if not ocrLock.acquire(timeout=lockWait):
        hang_exit(f"Text reading froze: another read held the lock for {lockWait} seconds")
        ocrLock.acquire()  # not the macro process, so there is nothing to restart
    try:
        # A read that queued on ocrLock before a probe timed out passed the check above, so the
        # check is repeated here, once this read holds the lock.
        _refuseAbandonedProbe()
        return ocrMac_(img)
    finally:
        ocrLock.release()

def ocrFunc(img):
    """Read text with whichever engine this Mac supports, loading it on first use."""
    global _timingInFlight  # TIMING: temporary
    st = time.time()  # TIMING: temporary
    loadOcrEngine()
    loaded = time.time()  # TIMING: temporary
    if loaded - st > 0.1:  # TIMING: temporary
        print(f"[timing] text engine load took {loaded - st:.1f}s")  # TIMING: temporary
    with _timingLock:  # TIMING: temporary
        _timingInFlight += 1  # TIMING: temporary
        overlapping = _timingInFlight - 1  # TIMING: temporary
    try:  # TIMING: temporary
        out = _ocrDispatch(img)
    finally:  # TIMING: temporary
        with _timingLock:  # TIMING: temporary
            _timingInFlight -= 1  # TIMING: temporary
    took = time.time() - loaded  # TIMING: temporary
    if took > 0.1:  # TIMING: temporary
        try:  # TIMING: temporary
            size = "x".join(str(n) for n in (img.shape[1::-1] if isinstance(img, np.ndarray) else img.size))  # TIMING: temporary
        except Exception:  # TIMING: temporary
            size = "?"  # TIMING: temporary
        names = []  # TIMING: temporary
        for depth in (2, 3, 4):  # TIMING: temporary
            try:  # TIMING: temporary
                frame = sys._getframe(depth)  # TIMING: temporary
                names.append(f"{frame.f_code.co_name}:{frame.f_lineno}")  # TIMING: temporary
            except ValueError:  # TIMING: temporary
                break  # TIMING: temporary
        callers = " < ".join(names)  # TIMING: temporary
        print(f"[timing] text read took {took:.1f}s, started {time.strftime('%H:%M:%S', time.localtime(loaded))}, image {size}, thread {threading.current_thread().name}, other reads running {overlapping}, from {callers}")  # TIMING: temporary
    return out
