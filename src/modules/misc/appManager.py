import ctypes
import os
import re
import signal
import subprocess
import sys
import time
import pyautogui as pag
from modules.logging import terminal
from modules.misc import roblox_launcher
#A cursor resting on a screen corner makes the next pyautogui call raise, which crashed the macro and the GUI.
#Every process that moves the mouse or presses keys imports this module, so it is turned off here once.
pag.FAILSAFE = False
from modules.screen import virtual_display
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
if IS_LINUX:
    from modules.controls import linux_input
    from modules.screen import linux_screen
elif not IS_WINDOWS:
    from AppKit import NSWorkspace
mw,mh = pag.size()

def runAppleScript(code):
    cmd = ''' osascript -e '{}' '''.format(code)
    os.system(cmd)

def isAppOpenMac(app="roblox"):
    #Roblox's background copy isn't an open Roblox: "open -a" on it brings up the home page, which then
    #looks like a game and keeps the macro from rejoining
    if app.lower() == "roblox":
        return isRobloxPlayerRunningMac()
    #only this macOS account's processes: another account can have its own Roblox open
    tmp = os.popen("ps -xf").read()
    return app.lower() in tmp.lower()

def _promptAccessibility(ax):
    """Best-effort native Accessibility prompt; callers report missing even if this fails."""
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFDictionaryCreate.restype = ctypes.c_void_p
    cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p), ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
    cf.CFRelease.restype = None
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
    ax.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]

    key = ctypes.c_void_p.in_dll(ax, "kAXTrustedCheckOptionPrompt")
    value = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
    if not key.value or not value.value:
        return
    keys = (ctypes.c_void_p * 1)(key)
    values = (ctypes.c_void_p * 1)(value)
    options = None
    try:
        options = cf.CFDictionaryCreate(
            None, keys, values, 1,
            ctypes.byref(ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.byref(ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryValueCallBacks")),
        )
        if options:
            ax.AXIsProcessTrustedWithOptions(options)
    finally:
        if options:
            cf.CFRelease(options)

def useSessionEventTap():
    """macOS 27.3 refuses input posted at the HID event tap unless Terminal has the old Accessibility
    grant, which can no longer be given. The session tap works once Terminal may control Roblox under
    System & App Protection Override. The HID tap also belongs to the account on the physical screen, so
    from an account running in the background (Screen Sharing, RmacDP) input would go to the wrong desktop.
    pyautogui, pynput and the macro's own events all post through CGEventPost, so pick the tap there. The
    account is checked for every event because it can move to the background while the macro runs."""
    import sys
    import Quartz
    from pynput.keyboard import _darwin as kb_darwin  # newer versions bind the function when imported, so it needs its own switch
    mouse_darwin = sys.modules.get("pynput.mouse._darwin")
    targets = [module for module in (kb_darwin, mouse_darwin) if module is not None and hasattr(module, "CGEventPost")]
    if hasattr(Quartz.CGEventPost, "hidAllowed"):
        for module in targets:
            module.CGEventPost = Quartz.CGEventPost
        return  # mouse.py and keyboard.py both call this
    preflight = getattr(Quartz, "CGPreflightPostEventAccess", None)  # missing before macOS 10.15
    systemPost = Quartz.CGEventPost

    def post(tap, event):
        if tap == Quartz.kCGHIDEventTap and not (
                post.hidAllowed and (Quartz.CGSessionCopyCurrentDictionary() or {}).get("kCGSSessionOnConsoleKey", True)):
            tap = Quartz.kCGSessionEventTap
        systemPost(tap, event)

    post.hidAllowed = preflight is None or preflight()
    Quartz.CGEventPost = post
    for module in targets:
        module.CGEventPost = post

def missingPermissions():
    """Names of the macOS permissions Terminal still needs. An API missing on an older macOS is skipped."""
    missing = []
    try:
        ax = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        if not ax.AXIsProcessTrusted():
            missing.append("Accessibility")
            try:
                _promptAccessibility(ax)
            except Exception:
                pass  # prompt setup is best-effort; Accessibility is already reported
    except (OSError, AttributeError):
        pass  # framework or function missing on this macOS, so skip the check
    try:
        cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        preflight = getattr(cg, "CGPreflightScreenCaptureAccess", None)
        request = getattr(cg, "CGRequestScreenCaptureAccess", None)
        if preflight is None and request is None:
            raise AttributeError  # neither API exists on this macOS
        granted = False
        if preflight is not None:
            preflight.restype = ctypes.c_bool
            granted = bool(preflight())
        if not granted and request is not None:
            # Preflight never prompts. Requesting also adds Terminal to the Screen Recording list.
            request.restype = ctypes.c_bool
            granted = bool(request())
        if not granted:
            missing.append("Screen & System Audio Recording")
    except (OSError, AttributeError):
        pass  # framework or function missing on this macOS, so skip the check
    return missing

def openWith(*args, timeout=30):
    """Run macOS open and return whether it worked. It can hang when Launch Services is stuck, so give up
    after the timeout instead of freezing the main app's crash recovery or the macro's rejoin."""
    try:
        return subprocess.run(["open", *args], timeout=timeout).returncode == 0
    except subprocess.TimeoutExpired:
        terminal.warn("macOS took too long to open an app")
        return False

def startRobloxBesideOtherAccount(cancelled=lambda: False):
    """Start Roblox when only another macOS account has it open. Returns whether it was started.
    Roblox's Info.plist sets LSMultipleInstancesProhibited, so open refuses to launch it in a second
    account. Running its executable directly is allowed."""
    if cancelled():
        return False
    try:
        listing = subprocess.run(["ps", "-Axo", "uid=,comm="], capture_output=True, text=True, check=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    if cancelled():
        return False
    owners = {int(line.split(None, 1)[0]) for line in listing.splitlines() if line.rstrip().endswith("/RobloxPlayer")}
    if not owners or os.getuid() in owners:
        return False
    app = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_("com.roblox.RobloxPlayer")
    if app is None or cancelled():
        return False
    #its own session, so closing Terminal doesn't close Roblox
    try:
        subprocess.Popen([os.path.join(app.path(), "Contents/MacOS/RobloxPlayer")], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True

def openAppMac(app="Roblox"):
    if not isAppOpenMac(app): return False
    runAppleScript('activate application "{}"'.format(app))
    openWith("-a", app)
    workspace = NSWorkspace.sharedWorkspace()
    for runningApp in workspace.runningApplications():
        if runningApp.localizedName() == app:
            runningApp.activateWithOptions_(1 << 1)
            break
    return True

def isAppFocusedMac(app="Roblox"):
    try:
        workspace = NSWorkspace.sharedWorkspace()
        frontmost = workspace.frontmostApplication()
        if not frontmost:
            return False
        frontmost_name = frontmost.localizedName() or ""
        app_name = app or ""
        frontmost_name = frontmost_name.lower()
        app_name = app_name.lower()
        return app_name in frontmost_name or frontmost_name in app_name
    except Exception:
        return False

def isRobloxPlayerRunningMac():
    """True while this macOS account has the Roblox player open; Roblox Studio and Roblox's menu bar helper do not match.
    After a quit, Roblox starts itself again in the background as "RobloxPlayer -launchToTray". The game itself can
    carry that argument too, so such a player only counts if it has a game window."""
    trayPids = set()
    try:
        listing = subprocess.run(["ps", "-xo", "pid=,comm="], capture_output=True, text=True, check=True, timeout=10).stdout
        for line in listing.splitlines():
            pid, _, path = line.strip().partition(" ")
            if path.rsplit("/", 1)[-1] != "RobloxPlayer":
                continue
            args = subprocess.run(["ps", "-o", "args=", "-p", pid], capture_output=True, text=True, timeout=10).stdout.split()
            if not args:
                continue  # it exited in the meantime
            if "-launchToTray" not in args:
                return True
            trayPids.add(int(pid))
    except (OSError, subprocess.SubprocessError):
        return True  # keep the old "still open" answer when the process list cannot be read
    return bool(trayPids) and ownsGameWindowMac(trayPids)

def ownsGameWindowMac(pids):
    """Whether one of these processes has a game window, also minimized or on another Space. True if macOS won't say."""
    try:
        import Quartz
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionAll | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    except Exception:
        return True
    if windows is None:
        return True
    return any(window.get("kCGWindowOwnerPID") in pids and _isAppWindowMac(window) for window in windows)

def _isAppWindowMac(window):
    """An ordinary window, not a menu bar item, an overlay or a tiny helper window."""
    bounds = window.get("kCGWindowBounds", {})
    return bool(window.get("kCGWindowLayer") == 0 and window.get("kCGWindowAlpha", 1)
                and min(bounds.get("Width", 0), bounds.get("Height", 0)) >= 50)

def robloxInFrontMac():
    """Whether Roblox owns the front window. None when it is closed. Raises when macOS won't list the windows.
    isAppFocusedMac can't follow changes in the macro process: NSWorkspace only updates on a run loop."""
    import Quartz
    windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    if windows is None:
        raise OSError("macOS did not list the open windows")
    for window in windows:
        if not _isAppWindowMac(window):
            continue
        if window.get("kCGWindowOwnerName") == "Roblox":
            return True
        break
    #Roblox on another Space or minimized isn't in this list, so ask for its process
    return False if isRobloxPlayerRunningMac() else None

def isRobloxPlayerFocusedMac(assumeOnFailure=True):
    """Whether the Roblox player is in front. A failed query counts as yes by default, so the idle keepalive keeps working."""
    # NSWorkspace keeps returning an old front app in the macro's child process, so ask lsappinfo each time.
    try:
        front = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, check=True, timeout=2).stdout.strip()
        # Sonoma users report front leaving out the 0x that info needs.
        front = re.sub(r"-(?=[0-9a-fA-F]+:$)", "-0x", front)
        info = subprocess.run(["lsappinfo", "info", "-only", "bundleid", front], capture_output=True, text=True, check=True, timeout=2).stdout
    except Exception:
        return assumeOnFailure
    # macOS 27 prints bundleID, older versions "CFBundleIdentifier". An app without one prints [ NULL ].
    bundle = re.search(r'(?:bundleID|"CFBundleIdentifier")=("[^"]*"|\[ NULL \])', info)
    return assumeOnFailure if bundle is None else bundle[1] == '"com.roblox.RobloxPlayer"'

def openDeeplink(link, cancelled=lambda: False):
    """Open a Roblox link. cancelled stops the retries, such as when the user skips the server."""
    if cancelled():
        return
    started = startRobloxBesideOtherAccount(cancelled=cancelled)
    now = time.monotonic()
    if started:
        # Keep retrying for the rest of this window even if a cancel starts a second attempt before registration finishes.
        openDeeplink._retryUntil = now + 20
    if cancelled():
        return
    deadline = getattr(openDeeplink, "_retryUntil", 0.0)
    if now >= deadline:
        openWith(link)
        return
    #open keeps failing until the new Roblox has registered with macOS
    while True:
        if cancelled():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        # A link sent just before the deadline still needs a few seconds for open to finish.
        if openWith(link, timeout=max(5, remaining)):
            openDeeplink._retryUntil = 0.0
            return
        if cancelled():
            return
        time.sleep(min(1, max(0, deadline - time.monotonic())))

def closeApp(app):
    runningApps = [
        runningApp
        for runningApp in NSWorkspace.sharedWorkspace().runningApplications()
        if (runningApp.localizedName() or "").casefold() == app.casefold()
    ]
    try:
        # -x anchors the name; the pattern matches Roblox's player and helpers but not RobloxStudio.
        killArgs = ["pkill", "-x", "Roblox([^S].*)?"] if app.casefold() == "roblox" else ["pkill", app]
        subprocess.call(killArgs, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        pass
    try:
        subprocess.run(["osascript", "-e", 'quit application "{}"'.format(app)], timeout=10)
    except subprocess.TimeoutExpired:
        terminal.warn(f"{app} took too long to quit")
    deadline = time.monotonic() + 10
    for runningApp in runningApps:
        while not runningApp.isTerminated():
            if time.monotonic() >= deadline:
                # A disconnected or frozen client can ignore both quit requests.
                runningApp.forceTerminate()
                break
            time.sleep(0.1)
    deadline = time.monotonic() + 5
    for runningApp in runningApps:
        while not runningApp.isTerminated():
            if time.monotonic() >= deadline:
                raise RuntimeError("{} did not exit. Close it before restarting the macro.".format(app))
            time.sleep(0.1)

def _sessionIdWin(pid):
    session = ctypes.c_ulong()
    return session.value if ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)) else None

def robloxPlayers():
    """This user's Roblox players as (pid, start time), so a later close can't reach anything started since."""
    import psutil
    if sys.platform == "darwin":
        names = {"robloxplayer"}
        mine = lambda process: process.uids().real == os.getuid()
    elif sys.platform == "win32":
        names = {exe.lower() for exe in ROBLOX_EXES}
        session = _sessionIdWin(os.getpid())
        if session is None:
            return set() # unknown would match every process whose session can't be read either
        mine = lambda process: _sessionIdWin(process.pid) == session
    else:
        return set()
    players = set()
    for pid in psutil.pids():
        try:
            #a new object each time: process_iter can keep the name and start time of a reused pid
            process = psutil.Process(pid)
            if process.name().lower() in names and mine(process):
                players.add((pid, process.create_time()))
        except psutil.Error:
            pass # it closed, or belongs to someone else
    return players

def quitRobloxPlayers(players, hold, stopped):
    """Close these robloxPlayers(): ask them to quit, wait briefly, then force them.
    hold() waits out a pause and returns True on Stop, which leaves them open; stopped() cuts a wait short."""
    if sys.platform == "darwin":
        def ask(pid):
            #by pid: "quit application" would also reach a Roblox the user has opened since
            from AppKit import NSRunningApplication
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if app is not None:
                app.terminate()
        #a background copy stuck on its settings ignores the quit request but ends on SIGTERM
        forces = [lambda pid, number=number: os.kill(pid, number) for number in (signal.SIGTERM, signal.SIGKILL)]
    elif sys.platform == "win32":
        def taskkill(*args):
            subprocess.run(["taskkill", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        def ask(pid):
            taskkill("/PID", str(pid))
        forces = [lambda pid: taskkill("/F", "/PID", str(pid))]
    else:
        return

    def left():
        return [pid for pid, _ in players & robloxPlayers()]

    def exited():
        deadline = time.monotonic() + 5
        while left():
            if stopped() or time.monotonic() >= deadline:
                return False
            time.sleep(0.25)
        return True

    try:
        if hold() or not left():
            return
        if sys.platform == "win32":
            noteOpenRoblox()
        for step in (ask, *forces):
            for pid in left():
                if hold():
                    return
                if pid not in left(): # it closed during a pause
                    continue
                #one process refusing, such as a reused pid, must not leave the others open
                try:
                    step(pid)
                except ProcessLookupError:
                    pass
                except (OSError, subprocess.SubprocessError) as error:
                    terminal.warn(f"Could not close Roblox: {error}")
            if exited() or hold():
                return
        if not stopped():
            terminal.warn("Roblox did not exit")
    except (OSError, subprocess.SubprocessError) as error:
        terminal.warn(f"Could not close Roblox: {error}")

def getWindowSize(windowName):
    if virtual_display.active() and "roblox" in windowName.lower():
        virtual_display.state(require_window=True)
        return (0, 0) + virtual_display.size()
    # Window not found, most likely fullscreen (but unfocused)
    return _findWindowMac(windowName) or (0, 0, mw, mh)

def _findWindowMac(windowName):
    """Bounds of the on-screen window with this name, or None."""
    import Quartz

    windowList = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListExcludeDesktopElements | Quartz.kCGWindowListOptionOnScreenOnly, 
        Quartz.kCGNullWindowID
    )
    
    for win in windowList:
        owner = win.get(Quartz.kCGWindowOwnerName, '')
        name = win.get(Quartz.kCGWindowName, '')
        title = f'{owner} {name}'.strip()
        
        if windowName.lower() in title.lower():
            bounds = win.get('kCGWindowBounds', {})
            if bounds:
                x = int(bounds.get('X', 0))
                y = int(bounds.get('Y', 0))
                w = int(bounds.get('Width', mw))
                h = int(bounds.get('Height', mh))
                return x, y, w, h
    return None

def robloxWindowVisibleMac():
    """False when there is no game window to capture, such as a minimized or hidden Roblox."""
    return _findWindowMac("roblox roblox") is not None

def enterRobloxFullscreen():
    """Make a windowed Roblox fullscreen so its title bar is gone and screen coordinates start at the top of the game."""
    import Quartz
    try:
        # HIServices exposes the same AX API without pulling in CoreText, which Mojave venvs
        # created before install_dependencies.command added pyobjc-framework-CoreText lack.
        import HIServices as AX
    except ImportError:
        try:
            import ApplicationServices as AX
        except ImportError:
            terminal.warn("Accessibility frameworks unavailable; skipping the Roblox fullscreen request.")
            return
    # The pid comes from the live window list. NSWorkspace's list goes stale in the macro's child process.
    for win in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListExcludeDesktopElements | Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID):
        if f'{win.get(Quartz.kCGWindowOwnerName, "")} {win.get(Quartz.kCGWindowName, "")}'.strip() == "Roblox Roblox":
            err, windows = AX.AXUIElementCopyAttributeValue(AX.AXUIElementCreateApplication(win[Quartz.kCGWindowOwnerPID]), "AXWindows", None)
            if err == 0 and windows:
                err, fullscreen = AX.AXUIElementCopyAttributeValue(windows[0], "AXFullScreen", None)
                if err == 0 and not fullscreen:
                    err = AX.AXUIElementSetAttributeValue(windows[0], "AXFullScreen", True)
                    if err != 0:
                        terminal.warn(f"Roblox fullscreen request failed with AX error {err}; window bounds may include the title bar.")
                    time.sleep(1.5) # the fullscreen animation
            return


# ---- Windows ----
# Roblox is found by its process, not its window title, so a browser tab named "Roblox" never matches.
# The website installer runs RobloxPlayerBeta.exe. The Microsoft Store version runs Windows10Universal.exe
# inside a window that ApplicationFrameHost.exe owns.
ROBLOX_EXES = ("RobloxPlayerBeta.exe", "Windows10Universal.exe")

if IS_WINDOWS:
    import psutil
    import pydirectinput
    pydirectinput.FAILSAFE = False #it has the same corner check as pyautogui, on every key
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]

    HWND = wintypes.HWND
    user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM), wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [HWND]
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetForegroundWindow.restype = HWND
    user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    user32.keybd_event.restype = None
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(wintypes.POINT)]
    user32.IsIconic.argtypes = [HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetAncestor.argtypes = [HWND, wintypes.UINT]
    user32.GetAncestor.restype = HWND
    user32.GetClassNameW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.FindWindowExW.argtypes = [HWND, HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = HWND
    user32.GetWindowLongW.argtypes = [HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)

def _robloxPids():
    names = {exe.lower() for exe in ROBLOX_EXES}
    return {process.pid for process in psutil.process_iter(["name"]) if (process.info["name"] or "").lower() in names}

def _windowText(hwnd, read):
    buffer = ctypes.create_unicode_buffer(256)
    read(hwnd, buffer, 256)
    return buffer.value

def _windowPid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value

def _storeRobloxContent(hwnd):
    """The Store version's drawing area, or None if hwnd is not its window frame."""
    if _windowText(hwnd, user32.GetClassNameW) != "ApplicationFrameWindow" or _windowText(hwnd, user32.GetWindowTextW) != "Roblox":
        return None
    return user32.FindWindowExW(hwnd, None, "ApplicationFrameInputSinkWindow", None) or None

def _robloxWindows(pids=None):
    """Visible windows of the Roblox player. For the Store version this is its content window inside the frame."""
    if pids is None:
        pids = _robloxPids()
    found = []
    if not pids:
        return found
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        if _windowPid(hwnd) in pids:
            found.append(hwnd)
        else:
            content = _storeRobloxContent(hwnd)
            if content:
                found.append(content)
        return True
    user32.EnumWindows(_WNDENUMPROC(visit), 0)
    return found

def _clientBounds(hwnd):
    """x, y, w, h of the window's content, excluding the title bar and borders."""
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right, rect.bottom

def isAppOpenWin(app="roblox"):
    return bool(_robloxPids())

def hasRobloxWindow():
    """False when Roblox is closed, including when only its tray icon is left."""
    return bool(_robloxWindows())

_inputWindow = None #the Roblox window and owner PID robloxWindowGone last saw

def robloxWindowGone():
    """hasRobloxWindow, reversed, and cheap enough to ask before every key press."""
    global _inputWindow
    if _inputWindow:
        hwnd, pid = _inputWindow
        if user32.IsWindowVisible(hwnd) and _windowPid(hwnd) == pid:
            return False
    hadWindow = _inputWindow is not None
    hwnd = next(iter(_robloxWindows()), None)
    _inputWindow = (hwnd, _windowPid(hwnd)) if hwnd else None
    if hadWindow and _inputWindow is None:
        #gathering holds the left button, which would stay down over whatever window is in front now
        user32.mouse_event(0x0004, 0, 0, 0, 0) #MOUSEEVENTF_LEFTUP
    return _inputWindow is None

def isAppFocusedWin(app="Roblox"):
    foreground = user32.GetForegroundWindow()
    if not foreground:
        return False
    pids = _robloxPids()
    if not pids:
        return False
    return _windowPid(foreground) in pids or any(user32.GetAncestor(hwnd, 2) == foreground for hwnd in _robloxWindows(pids))

def robloxInFrontWin():
    """Whether Roblox is the foreground window. None when it is closed. The lock screen, a permission prompt and
    Alt+Tab can leave no foreground window, which counts as not in front."""
    if isAppFocusedWin():
        return True
    return False if hasRobloxWindow() else None

def _focusWindowWin(hwnd):
    """Bring hwnd to the foreground, even when another process (like the Eel browser window) owns focus."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9) #SW_RESTORE
    if user32.GetForegroundWindow() == hwnd:
        return True
    if user32.SetForegroundWindow(hwnd) and user32.GetForegroundWindow() == hwnd:
        return True

    # Windows blocks SetForegroundWindow from background processes; attaching to the foreground thread transfers focus.
    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    attached_fg = False
    attached_target = False
    try:
        attached_fg = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
        attached_target = bool(
            target_tid and target_tid != cur_tid and target_tid != fg_tid and user32.AttachThreadInput(cur_tid, target_tid, True)
        )
        user32.BringWindowToTop(hwnd)
        user32.ShowWindow(hwnd, 5) #SW_SHOW preserves maximized state
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    if user32.GetForegroundWindow() == hwnd:
        return True

    # Last resort when AttachThreadInput is refused (e.g. different elevation/sandbox): hold Alt across SetForegroundWindow.
    user32.keybd_event(0x12, 0, 0x0001, 0) #VK_MENU, KEYEVENTF_EXTENDEDKEY
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.keybd_event(0x12, 0, 0x0001 | 0x0002, 0) #KEYEVENTF_KEYUP
    return user32.GetForegroundWindow() == hwnd

def robloxTakesText():
    """Whether typed text is sure to reach Roblox and no other app. False when that can't be told."""
    if IS_LINUX:
        window = linux_screen.roblox_window()
        return bool(window and window["focused"])
    if not IS_WINDOWS:
        return isRobloxPlayerFocusedMac(assumeOnFailure=False)
    if robloxWindowGone():
        return False
    window = _inputWindow #read once: another thread can clear it
    if not window:
        return False
    foreground = user32.GetForegroundWindow()
    if not foreground: #a window that just closed has no ancestor either, and the two would match
        return False
    # The window it just saw is cheap to compare, and Roblox can have another one
    return foreground == user32.GetAncestor(window[0], 2) or isAppFocusedWin()

def openAppWin(app="Roblox"):
    windows = _robloxWindows()
    if not windows:
        return False
    target = mainRobloxWindowWin(windows)
    if not target:
        target = next((w for w in windows if user32.IsIconic(user32.GetAncestor(w, 2) or w)), windows[0])
    hwnd = user32.GetAncestor(target, 2) or target #GA_ROOT: the Store version's frame, not its content window
    return _focusWindowWin(hwnd)

def openDeeplinkWin(link, cancelled=None):
    noteOpenRoblox()
    if cancelled and cancelled():
        return
    roblox_launcher.open_link(link)

def noteOpenRoblox():
    """Windows: remember which Roblox version is running, so join links open the same one."""
    paths = []
    # only players with a window: a version left in the tray isn't the one being played
    for pid in {_windowPid(hwnd) for hwnd in _robloxWindows()}:
        try:
            paths.append(psutil.Process(pid).exe())
        except psutil.Error:
            pass # it closed in the meantime, or Windows won't say where it runs from
    roblox_launcher.note_open_player(paths)

def closeAppWin(app):
    noteOpenRoblox()
    subprocess.call(["taskkill", "/F"] + [arg for exe in ROBLOX_EXES for arg in ("/IM", exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)

def mainRobloxWindowWin(windows=None):
    """The Roblox window the macro captures, the largest one, or None when none is open or all are minimised."""
    best, area = None, 0
    for hwnd in (_robloxWindows() if windows is None else windows):
        _, _, w, h = _clientBounds(hwnd)
        if w >= 200 and h >= 200 and w * h > area:
            best, area = hwnd, w * h
    return best

def getWindowSizeWin(windowName):
    hwnd = mainRobloxWindowWin()
    # Window not found or minimised, assume fullscreen
    return _clientBounds(hwnd) if hwnd else (0, 0, mw, mh)

def robloxWindowVisibleWin():
    return mainRobloxWindowWin() is not None

_fullscreenRequested = None #the window F11 was last pressed for

def enterRobloxFullscreenWin():
    """Press F11 for a windowed Roblox, which has a title bar. F11 only toggles, so it is never pressed
    for a window without a title bar or one it already pressed it for: a wrong guess would flip it back out."""
    global _fullscreenRequested
    hwnd = mainRobloxWindowWin()
    if not hwnd:
        return
    root = user32.GetAncestor(hwnd, 2) or hwnd #GA_ROOT: the Store version's frame, not its content window
    if root == _fullscreenRequested or not user32.GetWindowLongW(root, -16) & 0xC00000: #GWL_STYLE, WS_CAPTION
        return
    if not openAppWin():
        return
    time.sleep(0.3)
    if user32.GetForegroundWindow() != root: #F11 would go to another window, so try again on the next call
        return
    _fullscreenRequested = root
    pydirectinput.press("f11") #Roblox reads scancodes, which pyautogui doesn't send
    time.sleep(1.5) # the fullscreen animation

def missingPermissionsWin():
    return []

def robloxRunsAsAdmin():
    """True when Windows ignores the macro's clicks and keys because only Roblox runs as administrator."""
    if not IS_WINDOWS or ctypes.windll.shell32.IsUserAnAdmin():
        return False
    # A copy left in the tray only matters when no Roblox window is open.
    pids = {_windowPid(hwnd) for hwnd in _robloxWindows()} or _robloxPids()
    return any(_isElevated(pid) for pid in pids)

def _isElevated(pid):
    process = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return False
    token = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(process, 0x8, ctypes.byref(token)):  # TOKEN_QUERY
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED
        elevated, size = wintypes.DWORD(), wintypes.DWORD()
        read = advapi32.GetTokenInformation(token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(size))  # TokenElevation
        return bool(read and elevated.value)
    finally:
        if token:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(process)

# ---- Linux ----
# Roblox runs in Sober, Cordial or Nightcap. The macro opens it on X, which Wayland desktops also provide, because
# Wayland itself lets no app see another one's windows. Without a window, the macro takes Roblox to be fullscreen.

def isAppOpenLinux(app="roblox"):
    return linux_screen.is_roblox_open()

def isAppFocusedLinux(app="Roblox"):
    window = linux_screen.roblox_window()
    if window:
        return window["focused"]
    # Without a window to look at, only an app that X does see can be known to have the focus instead.
    return linux_screen.is_wayland() and not linux_screen.x_app_focused() and linux_screen.is_roblox_open()

def robloxInFrontLinux():
    """Whether Roblox has the focus. None when it is closed."""
    if isAppFocusedLinux():
        return True
    return False if linux_screen.is_roblox_open() else None

def openAppLinux(app="Roblox"):
    # A hidden game counts as closed, so that Start rejoins and opens it where the macro can see it
    if not linux_screen.is_roblox_open() or linux_screen.roblox_hidden():
        return False
    if linux_screen.focus_roblox():
        time.sleep(0.3)
    return True

def openDeeplinkLinux(link, cancelled=lambda: False):
    if cancelled():
        return
    # Unlike Roblox on Mac and Windows, Sober refuses a link while it is open and Cordial starts a second game
    if linux_screen.is_roblox_open():
        if not linux_screen.close_roblox():
            terminal.error(f"Could not close {linux_screen.roblox_app()}, so it can't open the join link")
            return
        if cancelled():
            return
    try:
        linux_screen.open_roblox(link)
    except OSError as error:
        terminal.error(f"Could not start {linux_screen.roblox_app()}: {error}")

def closeAppLinux(app):
    if not linux_screen.close_roblox():
        raise RuntimeError("{} did not exit. Close it before restarting the macro.".format(app))

def quitRobloxPlayersLinux(players, hold, stopped):
    if hold() or not players & linux_screen.roblox_instances():
        return
    if not linux_screen.close_roblox() and not stopped():
        terminal.warn("Roblox did not exit")

def getWindowSizeLinux(windowName):
    window = linux_screen.roblox_window()
    # Window not found, most likely fullscreen
    if not window or window["fullscreen"]:
        return 0, 0, mw, mh
    return window["bounds"]

def robloxWindowVisibleLinux():
    """False when X can't see the game window, so it may not be what a capture shows."""
    return linux_screen.roblox_window() is not None

_fullscreenAsked = None #the window fullscreen was last requested for

def enterRobloxFullscreenLinux():
    global _fullscreenAsked
    window = linux_screen.roblox_window()
    if not window or window["fullscreen"] or window["id"] == _fullscreenAsked:
        return
    _fullscreenAsked = linux_screen.make_roblox_fullscreen()
    time.sleep(1.5) # the fullscreen animation

def missingPermissionsLinux():
    """What stops the macro from working, in words for the user. Shares the screen again if that has ended."""
    problems = linux_input.input_problems()
    if problems:
        problems.append("Run install_dependencies.sh again to allow it. If it still does not work after that, log out and back in.")
    shareProblem = linux_screen.start_share()
    if shareProblem:
        problems.append(shareProblem)
    elif linux_screen.screen_size() != (mw, mh):
        problems.append("The screen size has changed since Fuzzy Macro was opened. Restart Fuzzy Macro.")
    return problems

if IS_LINUX:
    openApp = openAppLinux
    isAppOpen = isAppOpenLinux
    isAppFocused = isAppFocusedLinux
    robloxInFront = robloxInFrontLinux
    isRobloxPlayerFocused = isAppFocusedLinux
    openDeeplink = openDeeplinkLinux
    closeApp = closeAppLinux
    robloxPlayers = linux_screen.roblox_instances
    quitRobloxPlayers = quitRobloxPlayersLinux
    getWindowSize = getWindowSizeLinux
    robloxWindowVisible = robloxWindowVisibleLinux
    enterRobloxFullscreen = enterRobloxFullscreenLinux
    missingPermissions = missingPermissionsLinux
elif IS_WINDOWS:
    openApp = openAppWin
    isAppOpen = isAppOpenWin
    isAppFocused = isAppFocusedWin
    robloxInFront = robloxInFrontWin
    isRobloxPlayerFocused = isAppFocusedWin
    openDeeplink = openDeeplinkWin
    closeApp = closeAppWin
    getWindowSize = getWindowSizeWin
    robloxWindowVisible = robloxWindowVisibleWin
    enterRobloxFullscreen = enterRobloxFullscreenWin
    missingPermissions = missingPermissionsWin
else:
    openApp = openAppMac
    isAppOpen = isAppOpenMac
    isAppFocused = isAppFocusedMac
    robloxInFront = robloxInFrontMac
    isRobloxPlayerFocused = isRobloxPlayerFocusedMac
    robloxWindowVisible = robloxWindowVisibleMac
