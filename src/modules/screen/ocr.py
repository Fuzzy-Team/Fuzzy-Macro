from modules.controls.sleep import InterruptRequested, hang_exit, heartbeat
from modules.screen.screenshot import mssScreenshot, mw, mh
import numpy as np
import platform
import threading
import time

ocrLib = None
ocrmac = None
easyocrReader = None
visionLevel = None
useLangPref = False
_ocrDispatch = None
_engineLoaded = False
_engineLoadLock = threading.Lock()
# Only on macOS: Windows programs under Wine (CrossOver) can see the Mac's version file, and
# mac_ver() then fails on os.uname
mac_version = tuple(int(part) for part in platform.mac_ver()[0].split(".")[:2] if part.isdigit()) if platform.system() == "Darwin" else ()


def loadOcrEngine():
    """Load the OCR backend on the first read instead of at import.

    Every macro module imports this module, but only a few tasks read text.
    Loading ocrmac/Vision (or easyocr) and running the startup Vision probe
    here keeps those frameworks out of the macro's import path.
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

        if lib is None:
            try:
                import skimage.io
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
        else:
            visionLevel = "accurate"
            _ocrDispatch = ocrEasy
        _engineLoaded = True


def paddleBounding(b):
    #convert all values to int and unpack
    x1,y1,x2,y2 = [int(x) for x in b]
    return ([x1,y1],[x2,y1],[x2,y2],[x1,y2])

# The self-test runs on a daemon thread so the WAIT is bounded: worker.join waits at most this
# many seconds, then the timeout path calls hang_exit with a reason. The Vision call itself is not
# cancelled and may keep running in that thread. A first accurate read after a reboot measured 47 s
# on one Mac.
VISION_PROBE_TIMEOUT = 120

# The timed-out worker, if any. Only the timeout path stores a worker here; a later probe clears
# it once that worker has finished. No lock guards _stuckVisionWorker itself.
_stuckVisionWorker = None

class VisionProbeTimeout(RuntimeError):
    """Raised when hang_exit returns, either because this self-test timed out or because an
    earlier timed-out self-test is still running."""
    pass

def _refuseWhileProbeStuck():
    """Refuse a Vision read while an earlier self-test that timed out is still running.

    That worker's wait was bounded but its Vision call was not, so it can still be inside Vision
    when the read that started it returns. Starting another Vision call now would run two at once.
    Calls hang_exit with the reason and raises VisionProbeTimeout when hang_exit returns.
    """
    stuck = _stuckVisionWorker
    if stuck is not None and stuck.is_alive():
        guardReason = (
            "An earlier Apple Vision self-test is still running (it did not finish in "
            f"{VISION_PROBE_TIMEOUT} seconds)"
        )
        hang_exit(guardReason)
        raise VisionProbeTimeout(guardReason)

def probeVision():
    """Run accurateVisionWorks and wait at most VISION_PROBE_TIMEOUT seconds for it.

    The wait is bounded, not the Vision call: a probe that did not finish is abandoned on its
    daemon thread and may keep running. On timeout hang_exit is called with a reason. If hang_exit
    returns (it does nothing when no hang file is open), raise instead of continuing: a fallback
    would hide that the self-test did not finish.

    The worker is a daemon, so it cannot block interpreter exit, and it never takes ocrLock. A call
    that did not finish may still be running. Only a worker that timed out is remembered; if
    hang_exit returns, a later probe made while that worker is still running calls hang_exit again
    and raises VisionProbeTimeout without starting another thread.
    """
    global _stuckVisionWorker
    _refuseWhileProbeStuck()
    _stuckVisionWorker = None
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
        _stuckVisionWorker = worker
        reason = f"Apple Vision self-test did not finish in {VISION_PROBE_TIMEOUT} seconds"
        hang_exit(reason)
        raise VisionProbeTimeout(reason)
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

def ocrEasy(img):
    img = np.asarray(img)
    result = easyocrReader.readtext(img)
    return [[(x[0]), (x[1], x[2])] for x in result]

#read the blue notification text in the bottom right of the screen
def readBlueText(region=None):
    cap = mssScreenshot(*(region or (mw*3//4, mh//3*2, mw//4, mh//3)))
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
    """Vision runs one call at a time and can hang from any thread. If a call never returns, the
    next read gives up waiting after VISION_PROBE_TIMEOUT plus a margin and calls hang_exit
    (controls/sleep.py), which exits the process only where the hang watchdog was started; where
    it was not, the read waits for the lock with no timeout."""
    _refuseWhileProbeStuck()
    # This wait is longer than VISION_PROBE_TIMEOUT, the longest a probe's join can last.
    lockWait = VISION_PROBE_TIMEOUT + 30
    if not ocrLock.acquire(timeout=lockWait):
        hang_exit(f"Text reading froze: another read held the lock for {lockWait} seconds")
        ocrLock.acquire()  # not the macro process, so there is nothing to restart
    try:
        # A read that queued on ocrLock before a probe timed out passed the check above, so the
        # check is repeated here, once this read holds the lock.
        _refuseWhileProbeStuck()
        return ocrMac_(img)
    finally:
        ocrLock.release()

def ocrFunc(img):
    """Read text with whichever engine this Mac supports, loading it on first use."""
    loadOcrEngine()
    return _ocrDispatch(img)
