import pyautogui as pag
import sys
from modules.screen import virtual_display
import time
from modules.controls.sleep import heartbeat

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
if IS_LINUX:
    from modules.controls import linux_input
    from modules.controls.linux_input import Button, MouseController as Controller
else:
    from pynput.mouse import Button, Controller
if IS_WINDOWS:
    import ctypes
    from modules.misc.appManager import robloxWindowGone
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
elif sys.platform == "darwin":
    import Quartz
    from modules.misc.appManager import useSessionEventTap
    useSessionEventTap()

pynputMouse = Controller()

#On Windows, pyautogui and pynput place the cursor without sending any mouse input, so Roblox never
#saw it move and clicks did nothing. A pixel there and back tells it where the cursor is.
def reportMove():
    if IS_WINDOWS:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, 1, 0, 0, 0)
        time.sleep(0.02)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, -1, 0, 0, 0)

#move the mouse instantly
def teleport(x,y):
    x, y = virtual_display.to_global(x, y)
    if not virtual_display.input_allowed("move"):
        return
    pag.moveTo(x, y)
    reportMove()

def moveTo(x,y, delay = 0.1):
    x, y = virtual_display.to_global(x, y)
    if not virtual_display.input_allowed("move"):
        return
    pag.moveTo(x, y, delay)
    pynputMouse.position = (x, y)
    reportMove()

#pyautogui posts left button events without a click state, which makes WindowServer's gesture
#handling lag on macOS 27. Post them the way pyautogui does, plus click state 1.
def postLeftButton(eventType):
    heartbeat()
    if IS_WINDOWS:
        #like key presses, a click while Roblox has no window would land on whatever is in front. Releases still go through.
        if eventType == "down" and robloxWindowGone():
            return
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN if eventType == "down" else MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(pag.PAUSE)
        return
    if IS_LINUX:
        (linux_input.button_down if eventType == "down" else linux_input.button_up)()
        time.sleep(pag.PAUSE)
        return
    event = Quartz.CGEventCreateMouseEvent(None, eventType, tuple(pag.position()), Quartz.kCGMouseButtonLeft)
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, 1)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    time.sleep(pag.PAUSE) #pyautogui pauses after every call

# The virtual display can refuse a press. Its release would then end a drag on the user's own screen.
_down = False
_refused = False

#send a single press/release; posting through both pynput and pyautogui doubled every event
def mouseDown(kind="pointer"):
    """False when the press was held back."""
    global _down, _refused
    _refused = not _down # also covers a check that raises
    if not virtual_display.input_allowed(kind):
        return False
    _down, _refused = True, False
    postLeftButton("down" if IS_WINDOWS or IS_LINUX else Quartz.kCGEventLeftMouseDown)
    return True

def mouseUp():
    global _down
    if _refused:
        return
    _down = False
    postLeftButton("up" if IS_WINDOWS or IS_LINUX else Quartz.kCGEventLeftMouseUp)

def moveBy(x = 0,y = 0, pause=True):
    if not virtual_display.input_allowed("pointer"):
        return
    pag.move(x, y, _pause=pause)  
    reportMove()

def rightDragBy(x, y):
    """Send relative camera motion while the caller holds the right button."""
    if not virtual_display.input_allowed("drag"):
        return False
    if IS_WINDOWS:
        if robloxWindowGone():
            return False
        #Roblox reads relative motion while the right button is held, so absolute moves don't turn the camera
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, int(x), int(y), 0, 0)
        return
    if IS_LINUX:
        linux_input.move_by(x, y)
        return
    currentX, currentY = pag.position()
    event = Quartz.CGEventCreateMouseEvent(
        None, Quartz.kCGEventRightMouseDragged,
        (currentX + x, currentY + y), Quartz.kCGMouseButtonRight,
    )
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventDeltaX, int(x))
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventDeltaY, int(y))
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def click(kind="pointer"):
    try:
        mouseDown(kind)
        time.sleep(0.04)
    finally:
        mouseUp()

def clickToLeaveText(x, y):
    """Click here to leave a text box, which goes during Stop and Pause too."""
    if virtual_display.input_allowed("leave"):
        x, y = virtual_display.to_global(x, y)
        pag.moveTo(x, y, 0.1)
        pynputMouse.position = (x, y)
        reportMove()
        click("leave click")

def fastClick():
    if not virtual_display.input_allowed("pointer"):
        return
    try:
        pynputMouse.press(Button.left)
    finally:
        pynputMouse.release(Button.left)

def scroll(clicks, pause = False):
    if not virtual_display.input_allowed("pointer"):
        return
    if IS_WINDOWS:
        if robloxWindowGone():
            return
        #pyautogui passes the click count as the raw wheel delta, and one notch is 120. 200 per click is what
        #worked on the old windows branch; tune on real hardware
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(clicks * 200), 0)
        if pause:
            time.sleep(pag.PAUSE)
        return
    pag.scroll(clicks, _pause = pause)

def getPos():
    return virtual_display.to_local(*pag.position())

def dragTo(x, y, duration=0.6, button="left"):
    # Post the press and release through the shared helpers so they carry the macOS 27
    # click state and the Windows move report, and still release the button if the move
    # raises (a corner fail-safe, for example).
    if button != "left":
        gx, gy = virtual_display.to_global(x, y)
        if virtual_display.input_allowed("pointer"):
            pag.dragTo(gx, gy, duration, button=button)
        return

    if IS_WINDOWS or IS_LINUX:
        # a press while Roblox has no window would land on whatever is in front
        if IS_WINDOWS and robloxWindowGone():
            return
        mouseDown()
        try:
            moveTo(x, y, duration)
        finally:
            mouseUp()
        return

    # Resolve the target before pressing: a display error must not click the source item.
    gx, gy = virtual_display.to_global(x, y)
    if mouseDown() is False:
        return
    try:
        # pyautogui posts kCGEventLeftMouseDragged on macOS; skip its own down/up so the
        # helpers stay the only press/release. It also moves the cursor itself, so no
        # pynputMouse.position write is needed (pynput reads NSEvent's live position).
        pag.dragTo(gx, gy, duration, button="left", mouseDownUp=False)
    finally:
        mouseUp()
