"""Live detection overlay: a click-through window over the game that screen capture skips.

The AI gather patterns call publish() with the boxes they just detected. A helper process
(this file run as a script) owns the window, because a window needs its own main loop:
AppKit on macOS, a layered window on Windows. publish() writes boxes.json in a temp folder and the helper redraws from it.
The helper starts with a gather's first boxes and stop() ends it with the gather.
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

# Seconds a box stays on screen after the last publish, so a stalled scanner clears the overlay.
HOLD = 1.0
FILE = "boxes.json"
# Seconds between the helper's looks for new boxes, while some are showing and while none are.
TICK = 1 / 30.0
IDLE_TICK = 0.1
# Per box kind: RGB colour, opacity and line width.
STYLES = {
    "token": ((246, 236, 222), 0.85, 1.5),
    "target": ((255, 193, 58), 1.0, 3),
    "ignored": ((150, 142, 134), 0.6, 1.5),
    "sprinkler": ((104, 196, 255), 0.9, 2),
    "balloon": ((255, 146, 196), 0.9, 2),
    "bubble": ((120, 240, 214), 0.85, 1.5),
}
WINDOW_TITLE = "Fuzzy Macro Detection Overlay"
LABEL_INK = (30, 20, 12)
# Sizes below are for a game this wide. Bigger games scale them up.
BASE_WIDTH = 1280.0

_helper = {"directory": None, "process": None, "failed": False, "reader": None, "errors": []}
_lock = threading.Lock()

# The stream captures the screen too, so it never sees the window. It runs in the app's process and
# draws the boxes into its own frames, from this file.
STREAM_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "user", "stream_boxes.json")
# Whether a gather writes STREAM_FILE. Set from the settings before each one.
on_stream = False


def _write(path, origin, size, boxes):
    payload = {"time": time.time(), "x": origin[0], "y": origin[1], "w": size[0], "h": size[1], "boxes": boxes}
    try:
        with open(path + ".tmp", "w") as handle:
            json.dump(payload, handle)
        os.replace(path + ".tmp", path)
    except PermissionError:
        if sys.platform != "win32":
            raise
        # Windows refuses while a reader or a virus scanner has a file open. The next scan writes it again.


def publish(origin, size, boxes, wanted=None):
    """Show boxes at `origin` (screen points, top-left) over a `size` area. Boxes are (l, t, r, b, text, kind).
    Nothing is published when `wanted` returns False."""
    # A scan that outlives its gather can overlap the next one, and both would write the same temp file.
    with _lock:
        # Asked under the lock, so a late scan can't start the helper again after stop().
        if _helper["failed"] or (wanted is not None and not wanted()):
            return
        try:
            process = _helper["process"]
            if process is None:
                _start()
            elif process.poll() is not None:
                # The helper only exits on its own when it can't draw on this computer, so don't relaunch it.
                _fail(_helper_errors() or "the helper exited")
                return
            _write(os.path.join(_helper["directory"], FILE), origin, size, boxes)
        except (OSError, RuntimeError) as error:  # RuntimeError: no thread to read the helper's errors
            _fail(str(error))


def publish_to_stream(origin, size, boxes, wanted):
    """Pass boxes to the stream, in the same form as publish()."""
    with _lock:
        if wanted():
            _write(STREAM_FILE, origin, size, boxes)


def stop():
    """End the helper and delete its folder. The next publish() starts a new one, unless publishing
    was turned off after a failure."""
    with _lock:
        process = _helper["process"]
        # No later publish() may come to notice that the helper crashed.
        if process is not None and not _helper["failed"] and process.poll() not in (None, 0):
            _fail(_helper_errors() or "the helper exited")
        else:
            _stop()


def _fail(reason):
    """Stop publishing for the rest of the run and say why once. Gathering carries on without the overlay."""
    from modules.logging import terminal  # not at the top: the helper runs this file alone, without the modules folder
    _helper["failed"] = True
    _stop()
    terminal.warn(f"Detection overlay turned off: {reason}", every=0)  # _helper["failed"] limits it


def _read_errors(pipe, errors):
    """Keep the pipe's last line in `errors`, which belongs to one helper."""
    for line in pipe:
        if line.strip():
            errors[:] = [line.decode(errors="replace").strip()]
    pipe.close()


def _helper_errors():
    """The last line the helper printed."""
    if _helper["reader"] is not None:
        _helper["reader"].join(1)
    return "".join(_helper["errors"])


def _start():
    _helper["directory"] = tempfile.mkdtemp(prefix="fuzzy-overlay-")
    _helper["errors"] = []
    # A pipe catches what Python prints before the helper's own code runs, and leaves no file for Windows to hold open.
    _helper["process"] = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), _helper["directory"], str(os.getpid())],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    reader = threading.Thread(target=_read_errors, args=(_helper["process"].stderr, _helper["errors"]), daemon=True)
    reader.start()
    _helper["reader"] = reader


def _stop():
    process, directory = _helper["process"], _helper["directory"]
    _helper["process"] = _helper["directory"] = _helper["reader"] = None
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(2)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.wait(2)
            except subprocess.TimeoutExpired:
                pass
    if directory is None:
        return
    for _ in range(20):
        shutil.rmtree(directory, ignore_errors=True)
        if not os.path.exists(directory):
            break
        # Windows can't delete a file the helper has open, and it can outlive the python.exe
        # of a virtual environment that started it by a moment.
        time.sleep(0.05)


atexit.register(stop)


def _label_font(size):
    """The rounded system font, or the plain one before macOS 10.15."""
    from AppKit import NSFont

    font = NSFont.boldSystemFontOfSize_(size)
    descriptor = font.fontDescriptor()
    if descriptor.respondsToSelector_("fontDescriptorWithDesign:"):
        rounded = descriptor.fontDescriptorWithDesign_("NSCTFontUIFontDesignRounded")
        if rounded is not None:
            font = NSFont.fontWithDescriptor_size_(rounded, size) or font
    return font


def canvas_class():
    """The NSView that draws the boxes, top-left origin."""
    from AppKit import NSBezierPath, NSColor, NSFontAttributeName, NSForegroundColorAttributeName, NSString, NSView

    def color(rgb, alpha):
        red, green, blue = (value / 255.0 for value in rgb)
        return NSColor.colorWithSRGBRed_green_blue_alpha_(red, green, blue, alpha)

    def rounded(left, top, width, height, radius):
        # AppKit wants a radius no bigger than half the box.
        radius = min(radius, width / 2.0, height / 2.0)
        return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((left, top), (width, height)), radius, radius)

    class Canvas(NSView):
        boxes = []

        def isFlipped(self):
            return True

        def drawRect_(self, rect):
            scale = max(self.bounds().size.width / BASE_WIDTH, 1.0)
            attributes = {
                NSFontAttributeName: _label_font(13 * scale),
                NSForegroundColorAttributeName: color(LABEL_INK, 1.0),
            }
            # The target goes last so no other label covers it.
            for left, top, right, bottom, text, kind in sorted(self.boxes, key=lambda box: box[5] == "target"):
                rgb, alpha, line = STYLES.get(kind, STYLES["token"])
                color(rgb, alpha).set()
                outline = rounded(left, top, max(right - left, 1), max(bottom - top, 1), 6 * scale)
                outline.setLineWidth_(line * scale)
                outline.stroke()
                text = NSString.stringWithString_(text)
                width, height = text.sizeWithAttributes_(attributes)
                label_height = 18 * scale
                label_top = max(top - 21 * scale, 0)
                rounded(left, label_top, width + 12 * scale, label_height, 5 * scale).fill()
                text.drawAtPoint_withAttributes_((left + 6 * scale, label_top + (label_height - height) / 2), attributes)

    return Canvas


class BoxReader:
    """Reads a file of published boxes, parsing it only when it changes."""

    def __init__(self, path):
        self.path = path
        self.modified = self.data = None

    def latest(self):
        """The published boxes and where they go, or None when there is nothing to show."""
        try:
            status = os.stat(self.path)
            # HFS+ only keeps whole seconds, but every replace also brings a new file number.
            stamp = status.st_mtime_ns, status.st_ino
            if stamp != self.modified:
                with open(self.path) as handle:
                    self.data = json.load(handle)
                self.modified = stamp
        except (OSError, ValueError):
            # No file yet, or it was read mid-replace. Keep the last boxes and try again next time.
            pass
        data = self.data
        if data is not None and data["boxes"] and time.time() - data["time"] <= HOLD:
            return {key: data[key] for key in ("x", "y", "w", "h", "boxes")}
        return None


def draw_on_frame(frame, monitor, view):
    """Draw a BoxReader's boxes on a BGRA capture of `monitor`, which may have been resized. Returns a new frame."""
    import cv2

    frame = frame.copy()  # the capture may be handed out again
    ratio_x, ratio_y = frame.shape[1] / monitor["width"], frame.shape[0] / monitor["height"]
    scale = max(view["w"] * ratio_x / BASE_WIDTH, 1.0)
    font, font_size, pad = cv2.FONT_HERSHEY_DUPLEX, 0.45 * scale, round(5 * scale)

    # The target goes last so no other label covers it.
    for left, top, right, bottom, text, kind in sorted(view["boxes"], key=lambda box: box[5] == "target"):
        rgb, _, line = STYLES.get(kind, STYLES["token"])
        color = (*rgb[::-1], 255)
        left, right = (round((view["x"] + x - monitor["left"]) * ratio_x) for x in (left, right))
        top, bottom = (round((view["y"] + y - monitor["top"]) * ratio_y) for y in (top, bottom))
        if right < 0 or bottom < 0 or left >= frame.shape[1] or top >= frame.shape[0]:
            continue  # the game is on another display
        cv2.rectangle(frame, (left, top), (right, bottom), color, max(1, round(line * scale)))
        (width, height), _ = cv2.getTextSize(text, font, font_size, 1)
        label_height = height + 2 * pad
        label_top = max(top - label_height - pad // 2, 0)
        cv2.rectangle(frame, (left, label_top), (left + width + 2 * pad, label_top + label_height), color, cv2.FILLED)
        cv2.putText(frame, text, (left + pad, label_top + pad + height), font, font_size, (*LABEL_INK[::-1], 255), 1, cv2.LINE_AA)
    return frame


def _frames(directory, tick, parent_alive):
    """Until the macro exits, yield what to draw each time it changes: the published boxes and where
    they go, or None when there is nothing to show."""
    reader = BoxReader(os.path.join(directory, FILE))
    shown = None
    while True:
        tick(IDLE_TICK if shown is None else TICK)
        if not parent_alive():
            break
        view = reader.latest()
        if view != shown:
            shown = view
            yield view
    shutil.rmtree(directory, ignore_errors=True)


def _run_mac(directory, parent):
    from AppKit import (
        NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered, NSColor, NSScreen,
        NSWindow, NSWindowCollectionBehaviorCanJoinAllSpaces,
        NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorStationary,
        NSWindowSharingNone, NSWindowStyleMaskBorderless,
    )
    from Foundation import NSDate, NSMakeRect, NSRunLoop
    from Quartz import CGWindowLevelForKey, kCGCursorWindowLevelKey

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 1, 1), NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setOpaque_(False)
    window.setHasShadow_(False)
    window.setIgnoresMouseEvents_(True)
    # Cursor level: Fuzzy Display reports any window below it that sits over Roblox as covering the game.
    window.setLevel_(CGWindowLevelForKey(kCGCursorWindowLevelKey))
    window.setCollectionBehavior_(
        NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary
        | NSWindowCollectionBehaviorStationary)
    # Screen capture skips the window, so the macro never detects its own drawing.
    window.setSharingType_(NSWindowSharingNone)
    canvas = canvas_class().alloc().initWithFrame_(NSMakeRect(0, 0, 1, 1))
    window.setContentView_(canvas)

    def tick(seconds):
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(seconds))

    def parent_alive():
        try:
            os.kill(parent, 0)
        except OSError:
            return False
        return True

    placed = None
    for data in _frames(directory, tick, parent_alive):
        if data is None:
            window.orderOut_(None)
            continue
        geometry = (data["x"], data["y"], data["w"], data["h"])
        if geometry != placed:
            placed = geometry
            # Quartz measures from the top-left of the main screen, AppKit from its bottom-left.
            screen_height = NSScreen.screens()[0].frame().size.height
            window.setFrame_display_(NSMakeRect(data["x"], screen_height - data["y"] - data["h"], data["w"], data["h"]), False)
            canvas.setFrame_(NSMakeRect(0, 0, data["w"], data["h"]))
        canvas.boxes = [tuple(box) for box in data["boxes"]]
        canvas.setNeedsDisplay_(True)
        window.orderFrontRegardless()


def _windows_font(size):
    from PIL import ImageFont

    try:
        return ImageFont.truetype("segoeuib.ttf", size)
    except OSError:
        return ImageFont.truetype("arialbd.ttf", size)


def draw_boxes(size, boxes, font):
    """The boxes as an image in the form Windows draws: blue first, with the opacity already multiplied in."""
    from PIL import Image, ImageDraw

    scale = max(size[0] / BASE_WIDTH, 1.0)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def rounded(left, top, right, bottom, radius, **style):
        radius = int(min(radius, (right - left) / 2, (bottom - top) / 2))
        draw.rounded_rectangle((left, top, right, bottom), radius, **style)

    # The target goes last so no other label covers it.
    for left, top, right, bottom, text, kind in sorted(boxes, key=lambda box: box[5] == "target"):
        (red, green, blue), alpha, line = STYLES.get(kind, STYLES["token"])
        color = tuple(round(value * alpha) for value in (blue, green, red, 255))
        rounded(left, top, max(right, left + 1), max(bottom, top + 1), 6 * scale, outline=color, width=round(line * scale))
        label_top, label_height = max(top - 21 * scale, 0), 18 * scale
        rounded(left, label_top, left + draw.textlength(text, font=font) + 12 * scale, label_top + label_height, 5 * scale, fill=color)
        draw.text((left + 6 * scale, label_top + label_height / 2), text, fill=(*LABEL_INK[::-1], 255), font=font, anchor="lm")
    return image


def _windows_too_old():
    """Whether Windows is older than 10 version 2004. The plain build number can be the one of an older
    Windows that this Python is made to see; platform_version is the real one. A version below 10, which the
    macro doesn't run on, means the real one couldn't be read."""
    major, _, build = sys.getwindowsversion().platform_version
    return major >= 10 and build < 19041


def _run_windows(directory, parent):
    import ctypes
    from ctypes import wintypes

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
                    ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 7)]

    class BlendFunction(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ubyte) for name in ("operation", "flags", "opacity", "format")]

    # Boxes are in physical pixels, like the macro's own coordinates.
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    HANDLE, POINTER = wintypes.HANDLE, ctypes.POINTER
    user32.CreateWindowExW.restype = HANDLE
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, HANDLE, HANDLE, HANDLE, wintypes.LPVOID]
    user32.SetWindowDisplayAffinity.argtypes = [HANDLE, wintypes.DWORD]
    user32.GetWindowDisplayAffinity.argtypes = [HANDLE, POINTER(wintypes.DWORD)]
    user32.SetWindowLongW.argtypes = [HANDLE, ctypes.c_int, wintypes.LONG]
    user32.ShowWindow.argtypes = [HANDLE, ctypes.c_int]
    user32.SetWindowPos.argtypes = [HANDLE, HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.UpdateLayeredWindow.argtypes = [
        HANDLE, HANDLE, POINTER(wintypes.POINT), POINTER(wintypes.SIZE), HANDLE, POINTER(wintypes.POINT),
        wintypes.DWORD, POINTER(BlendFunction), wintypes.DWORD]
    user32.PeekMessageW.argtypes = [POINTER(wintypes.MSG), HANDLE, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.DispatchMessageW.argtypes = [POINTER(wintypes.MSG)]
    gdi32.CreateCompatibleDC.restype = gdi32.CreateDIBSection.restype = gdi32.SelectObject.restype = HANDLE
    gdi32.CreateCompatibleDC.argtypes = [HANDLE]
    gdi32.CreateDIBSection.argtypes = [HANDLE, POINTER(BitmapInfo), wintypes.UINT, POINTER(ctypes.c_void_p), HANDLE, wintypes.DWORD]
    gdi32.SelectObject.argtypes = [HANDLE, HANDLE]
    gdi32.DeleteObject.argtypes = [HANDLE]
    kernel32.OpenProcess.restype = HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [HANDLE, wintypes.DWORD]

    # WDA_EXCLUDEFROMCAPTURE makes screen capture skip the window, so the macro never detects its own
    # drawing. Before this version Windows can only black it out.
    if _windows_too_old():
        sys.exit("it needs Windows 10 version 2004 or newer")
    # WS_EX_TRANSPARENT (clicks go through) | WS_EX_TOPMOST | WS_EX_TOOLWINDOW (no taskbar
    # button) | WS_EX_NOACTIVATE, and WS_POPUP
    style = 0x20 | 0x8 | 0x80 | 0x8000000
    window = user32.CreateWindowExW(style, "STATIC", WINDOW_TITLE, 0x80000000,
                                    0, 0, 1, 1, None, None, None, None)
    if not window:
        raise ctypes.WinError(ctypes.get_last_error())
    affinity = wintypes.DWORD()
    if not (user32.SetWindowDisplayAffinity(window, 0x11)
            and user32.GetWindowDisplayAffinity(window, ctypes.byref(affinity))):
        raise ctypes.WinError(ctypes.get_last_error())
    if affinity.value != 0x11:
        sys.exit("Windows can't leave it out of screenshots")
    # GWL_EXSTYLE, WS_EX_LAYERED. Windows 10 refuses the call above on a window that is layered already.
    user32.SetWindowLongW(window, -20, style | 0x80000)
    macro = kernel32.OpenProcess(0x100000, False, parent)  # SYNCHRONIZE
    message = wintypes.MSG()

    def tick(seconds):
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):  # PM_REMOVE
            user32.DispatchMessageW(ctypes.byref(message))
        time.sleep(seconds)

    canvas = gdi32.CreateCompatibleDC(None)
    pixels = ctypes.c_void_p()
    bitmap = size = font = None
    visible = False
    for data in _frames(directory, tick, lambda: macro and kernel32.WaitForSingleObject(macro, 0) == 0x102):  # WAIT_TIMEOUT
        if data is None:
            user32.ShowWindow(window, 0)  # SW_HIDE
            visible = False
            continue
        if size != (data["w"], data["h"]):
            size = data["w"], data["h"]
            font = _windows_font(round(13 * max(size[0] / BASE_WIDTH, 1.0)))
            # A negative height puts the first row at the top.
            info = BitmapInfo(40, size[0], -size[1], 1, 32)
            created = gdi32.CreateDIBSection(None, ctypes.byref(info), 0, ctypes.byref(pixels), None, 0)
            if not created:
                raise ctypes.WinError(ctypes.get_last_error())
            gdi32.SelectObject(canvas, created)
            if bitmap:
                gdi32.DeleteObject(bitmap)
            bitmap = created
        ctypes.memmove(pixels, draw_boxes(size, data["boxes"], font).tobytes(), size[0] * size[1] * 4)
        if not user32.UpdateLayeredWindow(
                window, None, wintypes.POINT(data["x"], data["y"]), wintypes.SIZE(*size), canvas, wintypes.POINT(0, 0),
                0, BlendFunction(0, 0, 255, 1), 2):  # AC_SRC_ALPHA, ULW_ALPHA
            raise ctypes.WinError(ctypes.get_last_error())
        if not visible:
            # HWND_TOPMOST, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            user32.SetWindowPos(window, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
            visible = True


if __name__ == "__main__":
    if sys.platform == "darwin":
        _run_mac(sys.argv[1], int(sys.argv[2]))
    elif sys.platform == "win32":
        _run_windows(sys.argv[1], int(sys.argv[2]))
    else:
        sys.exit("it isn't available on this system")
