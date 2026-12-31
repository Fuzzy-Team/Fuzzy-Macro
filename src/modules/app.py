import atexit
import ctypes
import eel
import gevent
import json
import multiprocessing
import os
import queue
import signal
import subprocess
import sys
import time
from threading import RLock, Thread, current_thread, main_thread
import modules.controls.mouse as mouse
from modules.controls.hotkeys import release_inputs, watch_for_hotkeys
from modules.controls.sleep import HANG_FILE, summarize_hang
from modules.discord_bot.richPresence import RichPresenceManager
from modules.gather_session import gather_entries
from modules.logging import app_log, terminal, terminal_log
from modules.misc import messageBox, roblox_settings
from modules.misc.docs import docsUrl, guide
from modules.misc.ColorProfile import DisplayColorProfile
from modules.misc.appManager import getWindowSize, isRobloxPlayerRunningMac, missingPermissions, robloxRunsAsAdmin
from modules.misc.imageManipulation import adjustImage
from modules.reports import session_end
from modules.screen.imageSearch import locateImageOnScreen
from modules.submacros.convertAhkPattern import ahkPatternToPython
from modules.submacros.tadAltSync import host_sync


CRASH_RESTART_DELAYS = (2, 5, 15, 30, 60)
CRASH_STARTUP_WINDOW_SECONDS = 600
# The tunnel retries in the background, so the URL waiter outlasts the old fixed
# 15 s window, but a cloudflared that hangs without a URL must still give up.
STREAM_URL_WAIT_SECONDS = 60


def convertAhkPatterns(patterns_dir):
    """Convert the .ahk patterns in a folder. One that fails is reported and left out."""
    if not os.path.exists(patterns_dir):
        return
    for pattern in os.listdir(patterns_dir):
        if not pattern.endswith(".ahk"):
            continue
        pattern_path = os.path.join(patterns_dir, pattern)
        patternName = pattern.rsplit(".", 1)[0].lower()
        output_path = os.path.join(patterns_dir, f"{patternName}.py")
        # keep a converted pattern that is newer than its source, it may have been edited by hand
        if os.path.exists(output_path) and os.path.getmtime(output_path) >= os.path.getmtime(pattern_path):
            continue
        try:
            with open(pattern_path, "rb") as f:
                data = f.read()
            # Windows editors can save UTF-16 or an older encoding. Only comments use accents, so those can be lost.
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"
            python = ahkPatternToPython(data.decode(encoding, errors="replace").replace("\r\n", "\n"))
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(python)
            terminal.info(f"Converted: {pattern}")
        except Exception:
            messageBox.msgBox(title="Failed to convert pattern", text=f"There was an error converting {pattern}. The pattern will not be used.")


def getCrashRestartDelay(consecutiveCrashes):
    index = min(max(consecutiveCrashes, 1), len(CRASH_RESTART_DELAYS)) - 1
    return CRASH_RESTART_DELAYS[index]


def killProcess(proc):
    """Force-kill a child. Windows refuses a second TerminateProcess on a child that is already exiting,
    so a child that outlives terminate() is left to finish exiting instead of crashing the app."""
    try:
        proc.kill()
    except PermissionError:
        terminal.warn(f"Process {proc.pid} did not exit after terminate")

def offerFastCapture():
    """Offer to install the package fast screen captures need on macOS. Older installs don't have it."""
    from modules.misc import settingsManager
    from modules.screen import screen_stream
    if not screen_stream.package_missing():
        return
    terminal.warn("Fast screen capture is off: pyobjc-framework-ScreenCaptureKit is not installed")
    declined = settingsManager.getUserDataPath("fast_capture_declined.txt")
    # nobody may be there to answer when the launcher starts the macro
    if os.environ.get("FUZZY_AUTOSTART") == "1" or os.path.exists(declined):
        return
    choice = messageBox.msgBoxOkCancel(title="Faster screen capture", text="A package that makes screen checks much faster on this Mac is not installed.\n\nPress 'OK' to install it now, or 'Cancel' to keep using slower captures. You can install it later by running install_dependencies.command.")
    if choice is None:
        return
    if not choice:
        with open(declined, "w") as file:
            file.write("1")
        return
    error = screen_stream.install_package()
    if error:
        terminal.warn(f"Could not install fast screen capture: {error}")
        messageBox.msgBox(title="Could not install", text=f"Fast screen capture could not be installed. Run install_dependencies.command to try again.\n\n{error}")
    else:
        messageBox.msgBox(title="Faster screen capture", text="Installed. It is used the next time you start the macro.")

_exitHandlers = []
_shutdownLock = RLock()
_WIN_CLOSE_EVENTS = frozenset((2,))  # CTRL_CLOSE_EVENT
_consoleCtrlHandler = None
_consoleCtrlKernel32 = None


def _removeWindowsCloseHandler():
    global _consoleCtrlHandler, _consoleCtrlKernel32
    if _consoleCtrlHandler is not None and _consoleCtrlKernel32 is not None:
        try:
            _consoleCtrlKernel32.SetConsoleCtrlHandler(_consoleCtrlHandler, False)
        except Exception:
            pass
    _consoleCtrlHandler = None
    _consoleCtrlKernel32 = None


def _installWindowsCloseHandler(onClose):
    """Run onClose when the Windows console closes so held keys are released."""
    global _consoleCtrlHandler, _consoleCtrlKernel32
    if sys.platform != "win32":
        return False
    _removeWindowsCloseHandler()
    import ctypes.wintypes
    handlerType = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.DWORD)

    def handle(ctrlType):
        if ctrlType in _WIN_CLOSE_EVENTS:
            try:
                onClose(ctrlType)
            except Exception:
                pass
            return True
        return False

    callback = handlerType(handle)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.SetConsoleCtrlHandler.argtypes = [handlerType, ctypes.wintypes.BOOL]
    kernel32.SetConsoleCtrlHandler.restype = ctypes.wintypes.BOOL
    if kernel32.SetConsoleCtrlHandler(callback, True):
        # Keep the callback alive for the process lifetime so ctypes does not GC the thunk.
        _consoleCtrlHandler = callback
        _consoleCtrlKernel32 = kernel32
        return True
    return False


def warnAboutSettings(logger, setdat, fieldSettings, hop_only=False):
    """Log one warning about the Roblox and display settings that will break this run. Start goes ahead."""
    try:
        window = None
        if sys.platform == "win32":
            from modules.misc import appManager
            window = appManager.mainRobloxWindowWin()
        problems = roblox_settings.setting_problems(setdat, fieldSettings, hop_only=hop_only,
                                                    scale=roblox_settings.windows_display_scale(window))
        if problems:
            logger.webhook("Check your settings", "\n".join(problems), "orange", route_category="system")
    except Exception as error:
        terminal.warn(f"Couldn't check the Roblox settings: {error}")


def shutDown():
    """Run the app's exit cleanup once. main.py calls it before the interpreter shuts down, because early
    Python 3.12 releases can't start the threads that send Discord messages after that; atexit covers any other way out."""
    with _shutdownLock:
        while _exitHandlers:
            _exitHandlers.pop()()


def runApp(macroTarget):
    # First, so a failure below is in the log together with the version and system it happened on.
    import modules.logging.log as logModule
    import modules.misc.settingsManager as settingsManager
    try:
        terminal_log.start(logModule.getLogDir())
    except OSError as error:
        terminal.warn(f"Could not make the log folder, so there will be no log to export: {error}")
    terminal.startup(settingsManager.getMacroVersion())
    logModule.installCrashLog()

    terminal.info("Loading the window...")
    import gui
    import modules.screen.screenData as screenData
    from modules.controls.keyboard import keyboard as keyboardModule
    from modules.screen import virtual_display, windows_scale
    import modules.misc.appManager as appManager
    import modules.misc.diagnostics as diagnostics
    from modules.submacros.stream import cloudflaredStream

    if sys.version_info[1] <= 7:
        terminal.debug("start method set to spawn")
        multiprocessing.set_start_method("spawn")
    macroProc = None
    macroProcLock = RLock()
    nightHopRun = False
    sessionWatch = session_end.SessionWatch()
    setdat = {}  # onExit reads it, and the app can close before the main loop loads the settings
    macroProcStartedAt = 0.0
    nextRestartAt = 0.0
    crashRestartCount = 0
    displaySession = virtual_display.DisplaySession()
    screenData.setScreenData()
    screenInfo = screenData.getScreenData()
    terminal.info(f"Screen: {screenInfo['display_type']}, {screenInfo['screen_width']}x{screenInfo['screen_height']}")
    from modules.controls.bee_prompt_slot import register_bee_prompt_slot
    from modules.controls.interrupt_slot import register_interrupt_slot
    from modules.logging.stream_pin import register_stream_pin
    register_interrupt_slot()
    register_bee_prompt_slot()
    register_stream_pin()
    manager = multiprocessing.Manager()
    diagnostics.labelProcess(getattr(getattr(manager, "_process", None), "pid", None), "shared state")
    #value to control if macro main loop is running
    #0: stop (terminate process)
    #1: start (start process)
    #2: already running (do nothing)
    #3: already stopped (do nothing)
    #4: disconnected (rejoin)
    #6: paused (resume with F2 or /resume)
    # Shared memory, because walks read it every 10 ms. It has no lock, so killing a process can't strand one.
    run = multiprocessing.Value('i', 3, lock=False)
    # The macro process that is about to stop itself. It sets this before it waits for its last messages to be sent.
    stoppingPid = multiprocessing.Value('i', 0, lock=False)
    # 1 while a rejoin waits for the user to sign in to Roblox, maybe with a code from another app
    signInPending = multiprocessing.Value('i', 0, lock=False)
    gui.setRunState(3)
    logRepeats = app_log.Repeats()
    recentLogs = manager.list()  # Shared list to store recent log entries for discord bot
    gui.setRecentLogs(recentLogs)
    updateGUI = manager.Value('i', 0)
    refreshTasks = multiprocessing.Event()
    skipTask = manager.InterruptSlot()
    skipServer = manager.Value('i', 0)  # one-shot request to abandon the active private-server join
    status = manager.Value(ctypes.c_wchar_p, "none")
    ssaCommand = manager.Value(ctypes.c_wchar_p, "")  # SSA Roller tool <-> /ssa command
    beeCommand = manager.BeePromptSlot()  # Auto Gifted Basic Bee tool <-> Keep the bee / Reroll buttons
    presence = manager.Value(ctypes.c_wchar_p, "")
    logQueue = manager.Queue()
    app_log.setQueue(logQueue)
    discordMessageQueue = manager.Queue()
    planterCommandQueue = manager.Queue()
    playerListQueue = manager.Queue()  # channels waiting for a /players picture
    streamControlQueue = manager.Queue()
    gui.remoteStreamControl = streamControlQueue
    gui.remoteSkipTask = skipTask  # Fuzzy Remote skips and resets tasks and harvests planters the way the Discord bot does
    gui.remotePlanterCommands = planterCommandQueue
    gui.remoteProtocol = 2  # Launcher reads these for Fuzzy Remote: task, field and stream-link rotation
    standbyCommandQueue = manager.Queue()
    standbyState = manager.Namespace()
    standbyState.active = False
    standbyState.deadline = 0.0
    # Why the macro last stopped and what Start is waiting for, for Discord's /start reply and /status
    remoteState = manager.Namespace()
    remoteState.reason = ""
    remoteState.at = 0.0
    remoteState.waitingTool = False
    remoteState.signInPending = False
    remoteState.toolRunning = False
    remoteState.startedAt = 0.0
    remoteState.taskStart = ("", 0)  # one value, so a new task never shows with the time of the last
    pin_requests = manager.StreamPin()
    start_keyboard_listener_fn = watch_for_hotkeys(run)
    logger = logModule.log(logQueue, False, None, False, discordMessageQueue=discordMessageQueue)
    gui.configureToolRuntime(logger=logger, status=status, presence=presence, ssa_command=ssaCommand, bee_command=beeCommand)
    gui.remoteStatus = status
    gui.remotePresence = presence

    statusBeforePause = ""
    disconnectCheckAt = 0
    disconnectPopupIgnoredUntil = 0 #after a disconnect, so its pop-up isn't counted twice
    disconnectDetected = False
    robloxWindowSeenBy = None #the macro process that has had a Roblox window, for the Windows check below
    robloxWindowMisses = 0
    displayCheck = None #(macro process, thread, result) while a display error is checked for a closed Roblox
    robloxConfirmedClosed = False #the pending replacement is for a Roblox already seen to be closed
    hidePending = False #the pause's hide is waiting for another command to finish
    robloxClosedRestarts = 0 #macros replaced for a closed Roblox since one last played for a minute
    robloxPlayingChecks = 0

    #add missing defaults to the current profile's files and apply migrations
    settingsManager.ensureRuntimeData()
    settingsManager.initializeMacroProfile()
    try:
        diagnostics.recover()
    except Exception as error:
        terminal.warn(f"Could not close the last diagnostics session: {error}")

    convertAhkPatterns(settingsManager.getPatternsDir())

    stream = cloudflaredStream()
    gui.configureInteractiveReport(stream)
    standbyCaffeinateProc = None
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2

    def stopStandbyKeepAwake():
        """Stop only the caffeinate instance started by this macro."""
        nonlocal standbyCaffeinateProc
        if sys.platform == "win32":
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            return
        if standbyCaffeinateProc is None:
            return
        if standbyCaffeinateProc.poll() is None:
            try:
                standbyCaffeinateProc.terminate()
                standbyCaffeinateProc.wait(timeout=2)
            except Exception:
                try:
                    standbyCaffeinateProc.kill()
                    standbyCaffeinateProc.wait(timeout=2)
                except Exception:
                    pass
        standbyCaffeinateProc = None

    def startStandbyKeepAwake():
        nonlocal standbyCaffeinateProc
        if sys.platform == "win32":
            #applies to the calling thread until stopStandbyKeepAwake runs on it
            return bool(ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED))
        if standbyCaffeinateProc is not None and standbyCaffeinateProc.poll() is None:
            return True
        try:
            standbyCaffeinateProc = subprocess.Popen(
                # -w ends caffeinate when the macro exits, even if it is killed
                ["/usr/bin/caffeinate", "-di", "-w", str(os.getpid())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as e:
            terminal.warn(f"Failed to start Macro Standby keep-awake process: {e}")
            standbyCaffeinateProc = None
            return False

    def resetStreamPin():
        try:
            return pin_requests.reset()
        except (EOFError, OSError):
            # The manager can be gone on shutdown. Don't interrupt input release.
            return None

    def finishDiscordMessages(timeout=20):
        """Give Discord messages that are still queued time to go out. Returns whether they all did."""
        deadline = time.monotonic() + timeout
        finished = logModule.finishMessages(timeout)
        if botCanSend():
            botFinished = []

            def waitForBot():
                try:
                    discordMessageQueue.join()
                    botFinished.append(True)
                except (EOFError, OSError):
                    pass  # the queue's process is gone

            # The queue's join has no timeout, so it waits on its own thread.
            waiting = Thread(target=waitForBot, daemon=True)
            waiting.start()
            waiting.join(max(0, deadline - time.monotonic()))
            finished = finished and bool(botFinished)
        return finished

    def botCanSend():
        """run_macro.command stops the bot and the queue's process together with the app."""
        try:
            discordMessageQueue.qsize()
            return bool(discordBotProc and discordBotProc.is_alive())
        except (EOFError, OSError, NameError):
            return False
        except NotImplementedError:
            return True

    def onExit():
        fromMain = current_thread() is main_thread()
        # Release held inputs before any blocking shutdown step (such as waiting on diagnostics),
        # so a Windows console close during shutdown never leaves keys stuck past the 5s deadline.
        release_inputs()
        if fromMain:
            for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
                if sig is not None:
                    signal.signal(sig, signal.SIG_IGN)  # a second one must not cut the cleanup short
            sessionOpen = sessionWatch.active  # also true while a Stop is still making its report
            stopReportQueued = sessionWatch.reportQueued
            try:
                # before the children go, so they can hand over their last capture totals
                diagnostics.stop("app closed", wait=True)
            except Exception as error:
                terminal.warn(f"Could not finish the diagnostics session: {error}")
        stopStandbyKeepAwake()
        try:
            # let the macro process see the stop and clean up before stopApp ends it
            run.value = 0
        except Exception:
            # the shared-state process can be gone when the whole process group was signalled;
            # stopApp below still has to stop the macro and release held keys
            pass
        # Off the main thread (Windows CTRL_CLOSE_EVENT gives ~5s before hard-killing the process):
        # stop the macro fast, skip gevent/Eel UI calls, and leave the out-of-process sessionWatch
        # helper to deliver the final report without duplicates.
        try:
            stopApp(fast=not fromMain)
        except Exception as e:
            terminal.warn(f"Error during shutdown cleanup: {e!r}")
        if not fromMain:
            try:
                diagnostics.stop("app closed", wait=False)
            except Exception as error:
                terminal.warn(f"Could not finish the diagnostics session: {error}")
        displaySession.close()
        if fromMain:
            gui.closeWindow()
        # Reset timed bear quest states on exit so macro resumes checking next run
        try:
            settingsManager.saveSettingFile("brown_bear_quest_state", 0, settingsManager.getUserDataPath("timings.txt"))
        except Exception:
            pass
        try:
            settingsManager.saveSettingFile("black_bear_quest_state", 0, settingsManager.getUserDataPath("timings.txt"))
        except Exception:
            pass
        if fromMain:
            # The macro has stopped and released its keys. The Discord bot still runs, as it may carry the report.
            botMessages = None
            reportSent = False
            if not botCanSend():
                botMessages = logger.discordMessageQueue = queue.Queue()  # sent from here instead
            if sessionOpen:
                # Reading the screen could bring Roblox to the front just as the user closes the app.
                session_end.sendSessionReport(logger, setdat, time.time(), readScreen=False)
            try:
                reportSent = finishDiscordMessages()
                if botMessages is not None:
                    reportSent = session_end.sendBotMessages(logger, setdat, botMessages, 15) and reportSent
                if discordBotProc and not botCanSend() and (stopReportQueued or botMessages is None):
                    reportSent = False  # the report was with the bot, which is gone
            except Exception as error:
                terminal.warn(f"Could not finish sending Discord messages: {error!r}")
            if reportSent:
                sessionWatch.end()  # otherwise the helper sends the report once the app is gone
        botJoin = 2 if fromMain else 0.75
        try:
            if discordBotProc and discordBotProc.is_alive():
                discordBotProc.terminate()
                discordBotProc.join(timeout=botJoin)
                if discordBotProc.is_alive():
                    killProcess(discordBotProc)
                    discordBotProc.join(timeout=botJoin)
                keyboardModule.releaseShortcut()  # a /finditem in the bot may have been typing
        except NameError:
            pass
        try:
            if richPresenceManager:
                richPresenceManager.stop()
        except NameError:
            pass
        if fromMain:
            _removeWindowsCloseHandler()
        
    def stopApp(keepReport=False, fast=False):
        nonlocal macroProc, startCancelled
        # Remote Stop and standby bypass gui.stop(). Retire the request before publishing 3:
        # a new hop can arrive as soon as Start is accepted again.
        startCancelled = True
        if not fast:
            gui.cancelHopRequests()
        release_inputs()
        release_inputs()
        with macroProcLock:
            proc = macroProc
            macroProc = None
        if proc:
            try:
                diagnostics.stop("macro stopped")
                if proc.is_alive():
                    # Give the macro process a chance to observe run.value == 0 and run
                    # gather cleanup hooks, including AI gather video finalization.
                    stop_wait_deadline = time.time() + (0.4 if fast else 1)
                    while proc.is_alive() and time.time() < stop_wait_deadline:
                        release_inputs()
                        release_inputs()
                        proc.join(timeout=0.05)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(timeout=0.75 if fast else 2)
                    if proc.is_alive():
                        killProcess(proc)
                        proc.join(timeout=0.5 if fast else 2)
                keyboardModule.releaseShortcut()  # a macro that died on its own may have left it down too
            except BaseException:
                with macroProcLock:
                    if macroProc is None and proc.is_alive():
                        macroProc = proc  # leave the child reachable for Stop recovery
                raise
        # a normal Stop leaves a requested report link up so the session report can still be opened
        if keepReport:
            stream.stopVideo()
        else:
            stream.stop()
        resetStreamPin()
        release_inputs()
        release_inputs()
    
    def noteStopped(reason):
        """Record why the macro is stopped for Discord's /start reply and /status. Call it before
        run says 3: the bot reads the reason once it sees the stopped state."""
        try:
            remoteState.reason = reason
            remoteState.at = time.time()
        except (EOFError, OSError):
            pass  # the shared-state process can be gone during shutdown

    def reportStopped(reason):
        """Tell the window and Discord that the macro is stopped, and why."""
        noteStopped(reason)
        run.value = 3
        showRunState(3)

    def stopRestarting(message, reason):
        nonlocal macroProc, macroProcStartedAt, nextRestartAt
        release_inputs()
        if macroProc and macroProc.is_alive():
            killProcess(macroProc)
            macroProc.join(timeout=2)
            keyboardModule.releaseShortcut()
        # Only the bot can add Start again / Dismiss buttons: it reads the marker. By webhook the alert is text, as before.
        logger.webhook("", message, "red", ping_category="ping_critical_errors", extra={"_stopAlert": True})
        diagnostics.stop(reason)
        sessionWatch.end()
        macroProc = None
        macroProcStartedAt = 0.0
        nextRestartAt = 0.0
        reportStopped(message)
        # No restart owns the session resources now. The normal stop
        # path tears the stream down in stopApp(), so a public tunnel
        # must not outlive a session that gave up on restarting.
        stream.stop()
        resetStreamPin()
        # No restart owns the virtual display now, so release it.
        displaySession.close()

    def rejoinAfterRobloxClosed():
        nonlocal disconnectDetected, robloxClosedRestarts, robloxConfirmedClosed
        if disconnectDetected:
            return
        robloxClosedRestarts += 1
        if robloxClosedRestarts <= len(CRASH_RESTART_DELAYS):
            disconnectDetected = robloxConfirmedClosed = True
            return
        stopRestarting(f"Macro stopped after Roblox closed {robloxClosedRestarts} times in a row. Check that Roblox opens before starting again.",
                       "macro stopped after repeated Roblox closures")

    def startMacroProcess():
        nonlocal macroProc, disconnectDetected, robloxPlayingChecks, robloxConfirmedClosed
        # all belong to the previous process, and one that ended around a rejoin left
        # "rejoining", which would hide this one's disconnects
        disconnectDetected = robloxConfirmedClosed = False
        robloxPlayingChecks = 0
        stoppingPid.value = signInPending.value = 0
        status.value = ""
        with macroProcLock:
            if quitRequested:
                sys.exit(0)
            proc = multiprocessing.Process(target=logModule.runLogged, args=(macroTarget, status, logQueue, updateGUI, run, skipTask, presence, discordMessageQueue, planterCommandQueue, skipServer, signInPending, playerListQueue), kwargs={"stoppingPid": stoppingPid}, daemon=True)
            proc.start()
            macroProc = proc
        diagnostics.labelProcess(proc.pid, "macro")
        if sys.platform == "darwin":
            try:
                # Watch the worker so Stop, crashes and forced termination release the assertion.
                subprocess.Popen(
                    ["/usr/bin/caffeinate", "-di", "-w", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as error:
                terminal.warn(f"Failed to start macro keep-awake process: {error}")
        return proc

    def showRunState(state):
        gui.setRunState(state)
        try:
            gui.toggleStartStop()
        except Exception:
            pass  # eel may not be ready yet

    _exitHandlers.append(onExit)
    atexit.register(shutDown)
    # run_macro.command stops the app with SIGTERM, and closing the Terminal window sends SIGHUP
    # (Windows has no SIGHUP). Exit through SystemExit so onExit still stops the macro and releases keys.
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, lambda signum, frame: sys.exit(0))
    quitRequested = []
    if sys.platform == "win32":
        # gevent's Windows loop can swallow a KeyboardInterrupt raised inside its callbacks,
        # so Ctrl+C only marks the quit and the main loop exits through SystemExit.
        signal.signal(signal.SIGINT, lambda signum, frame: quitRequested.append(signum))
        # Closing the console window sends CTRL_CLOSE_EVENT without running Python signal handlers.
        def onConsoleClose(ctrlType):
            quitRequested.append(ctrlType)
            # Stop the macro and release held inputs immediately before blocking on _shutdownLock,
            # in case main-thread shutdown is waiting on diagnostics near the 5s close deadline.
            try:
                run.value = 0
            except Exception:
                pass
            try:
                release_inputs()
            except Exception:
                pass
            shutDown()

        _installWindowsCloseHandler(onConsoleClose)

    gui.run = run
    settingsManager.setAppRunState(run)
    gui.launch()
    # Ensure GUI loads current settings immediately on open (adds missing default task priorities)
    try:
        gui.updateGUI()
    except Exception:
        pass
    
    # Start keyboard listener after GUI launch to ensure it's on the main thread (required on macOS)
    # This prevents TIS/TSM errors on macOS
    start_keyboard_listener_fn()
    terminal.info("Ready. Start the macro from the window or with its hotkey")
    
    #color profile, screen recording and keyboard access only apply to macOS
    if sys.platform == "darwin":
        try:
            colorProfileManager = DisplayColorProfile()
            currentProfileColor = colorProfileManager.getCurrentColorProfile()
            if not "sRGB" in currentProfileColor:
                try:
                    if messageBox.msgBoxOkCancel(title="Incorrect Color Profile", text=f"You current display's color profile is {currentProfileColor} but sRGB is required for the macro.\nPress 'Ok' to change color profiles"):
                        colorProfileManager.resetDisplayProfile()
                        colorProfileManager.setCustomProfile("/System/Library/ColorSync/Profiles/sRGB Profile.icc")
                        messageBox.msgBox(title="Color Profile Success", text="Successfully changed the current color profile to sRGB")

                except Exception as e:
                    messageBox.msgBox(title="Failed to change color profile", text=e)
        except Exception:
            pass  # An unavailable color profile must not prevent startup.
    
        try:
            result = subprocess.run(
                ["defaults", "read", "com.apple.universalaccess", "KeyboardAccessEnabled"],
                capture_output=True,
                text=True
            )
            value = result.stdout.strip()
            if value == "1":
                messageBox.msgBox(title="Full Keyboard Access", text = "Full Keyboard Access is enabled. The macro will not work properly\
                    \nTo disable it, go to System Settings -> Accessibility -> Keyboard -> uncheck 'Full Keyboard Access'")
        except Exception as e:
            terminal.warn(f"Could not read Full Keyboard Access: {e}")

        Thread(target=offerFastCapture, name="fast-capture-offer", daemon=True).start()

    discordBotProc = None
    prevDiscordBotToken = None
    prevDiscordCommandStyle = None
    discordBotStartedAt = 0.0
    prevRunState = run.value  # Track previous run state for GUI updates
    autoStopStartTime = None
    autoStopDeadline = None
    autoStopHours = 0.0
    
    richPresenceManager = None
    
    # Cache settings for main GUI loop to avoid reloading every 0.5 seconds
    gui_settings_cache = {}
    last_gui_settings_load = 0
    last_task_refresh = time.monotonic()
    gui_settings_cache_duration = 1.0  # Reload settings every 1 second max

    def parseAutoStopHours(settings):
        try:
            hours = float(settings.get("auto_stop_after", 0) or 0)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, hours)

    cloudflaredDialogs = []  # threads showing that it is missing

    def startStreamIfNeeded(settings):
        # Retry a failed URL file write before an already-active video skips the start.
        stream.retryStreamURLSync()
        if stream.videoActive:
            return True

        def postStreamStarted(url):
            # The announced link must open the screen, which publicURL alone does not.
            url = stream.streamURL or url
            pin = logModule.delivery_uses_bot_commands(settings) and settings.get("pin_stream_url", False)
            logger.webhook("Stream Started", f'Stream URL: {url}', "purple", route_category="stream",
                           streamPin=(pin_requests, generation) if pin and generation is not None else None)

        def postStreamFailed():
            logger.webhook("", 'Stream could not start. Check terminal for more info', "red", ping_category="ping_critical_errors", route_category="stream",
                           appLog=("Stream", f"The stream could not start. The reason is in {app_log.detailsPlace()}."))

        def waitForStreamURL(launch):
            # The tunnel retries in the background, so watch this launch until it
            # publishes, ends, or STREAM_URL_WAIT_SECONDS passes: a URL that only
            # appears after a retry must still be announced.
            deadline = time.monotonic() + STREAM_URL_WAIT_SECONDS
            while time.monotonic() < deadline:
                time.sleep(0.1)
                url = stream.publicURL
                if url:
                    # Never announce a URL that belongs to a newer start.
                    if stream.cfToken is launch.token:
                        postStreamStarted(url)
                    return
                if launch.done.is_set():
                    # The worker finished: check once more for a URL published on its
                    # way out, then report only a launch that failed and was not
                    # retired by a stop() or a newer start() since.
                    url = stream.publicURL
                    if url and stream.cfToken is launch.token:
                        postStreamStarted(url)
                    elif stream.shouldReportFailed(launch):
                        postStreamFailed()
                    return
                if stream.cfToken is not launch.token or not stream.streaming:
                    # Covers the window between an abandon and done being set: a launch
                    # that already gave up reports here rather than waiting for the cap.
                    if stream.shouldReportFailed(launch):
                        postStreamFailed()
                    return

            # Still launching but nothing published: give up on this hung launch so a
            # later start() is not refused by a stale streaming flag. stop() is not
            # called, so the HTTP server thread stays up for a later start.
            abandoned, keptURL = stream._abandonTunnel(launch.token, launch, keepPublished=True)
            if abandoned:
                # The abandon released _cfLock before terminating the process, so a
                # start() can land here; report only if this launch still describes
                # the stream.
                if stream.shouldReportFailed(launch):
                    postStreamFailed()
            elif keptURL:
                postStreamStarted(keptURL)
            elif stream.shouldReportFailed(launch):
                # A worker that gave up inside the last poll interval already retired
                # this launch; report it here instead of staying silent.
                postStreamFailed()

        if stream.isCloudflaredInstalled():
            generation = resetStreamPin()
            logger.webhook("", "Starting Stream...", "light blue", route_category="stream")
            launch = stream.start(settings.get("stream_resolution", 0.75))
            Thread(target=waitForStreamURL, args=(launch,), daemon=True).start()
            return True

        # Not waited for: a /start or /stream enable from Discord held up /stop until someone clicked OK at the computer.
        title, text = "Cloudflared not installed", "Cloudflared is required for streaming but is not installed. Installation instructions: " + docsUrl('discord-setup/stream-setup')
        logger.webhook(title, text, "red", route_category="system")
        # The dialog stays over the game until someone clicks OK, so it is only for those who don't get the message
        # in Discord, and only one is open at a time.
        if not logger.can_send(title, "system") and not any(dialog.is_alive() for dialog in cloudflaredDialogs):
            cloudflaredDialogs.append(showMessageBoxLater(title, text))
        return False

    def retireUnpublishedReport(launch):
        # The Discord reply gives up after STREAM_URL_WAIT_SECONDS, so a tunnel with no link by then is closed.
        deadline = time.monotonic() + STREAM_URL_WAIT_SECONDS
        while time.monotonic() < deadline:
            time.sleep(0.5)
            if stream.publicURL or launch.done.is_set():
                return
        stream._abandonTunnel(launch.token, launch, keepPublished=True)

    def processStreamControlCommands(settings):
        stream.expireReport()
        stream.configure(settings)
        while not streamControlQueue.empty():
            try:
                command = streamControlQueue.get_nowait()
            except Exception:
                break

            action = str(command.get("action", "")).lower()
            if action == "report":
                # Discord /interactivereport: bring the server and tunnel up without the video.
                # A request older than the command's wait already got its failure reply, so it opens nothing.
                requestedAt = command.get("requested_at")
                if requestedAt and time.time() - float(requestedAt) > STREAM_URL_WAIT_SECONDS:
                    continue
                alreadyUp = stream.streaming
                launch = stream.startReport()
                if not alreadyUp and launch is not None:
                    Thread(target=retireUnpublishedReport, args=(launch,), daemon=True).start()
            elif action == "enable":
                if run.value in (2, 4, 6):
                    startStreamIfNeeded(settings)
            elif action == "rotate":
                # A new quick tunnel gets a new address, which retires the old viewing link.
                if stream.videoActive:
                    resetStreamPin()
                    stream.stopVideo()
                    if run.value in (2, 4, 6):
                        startStreamIfNeeded(settings)
            elif action == "disable":
                if stream.videoActive:
                    resetStreamPin()
                    stream.stopVideo()
                    logger.webhook("Stream Stopped", "Stream disabled from Discord.", "orange", route_category="stream")
                elif not stream.streaming:
                    stream.stop()

    def processStandbyCommands():
        nonlocal richPresenceManager, nextRestartAt
        while not standbyCommandQueue.empty():
            try:
                command = standbyCommandQueue.get_nowait()
            except Exception:
                break

            action = str(command.get("action", "")).lower()
            if action == "quit":
                # Sent by Discord /close. SystemExit runs onExit; a Windows process kill would skip it.
                sys.exit(0)
            if action == "disable":
                stopStandbyKeepAwake()
                standbyState.active = False
                standbyState.deadline = 0.0
                if run.value in (0, 3):
                    status.value = "idle_main_menu"
                logger.webhook("Macro Standby Disabled", "The macro remains stopped.", "orange", route_category="macro_status")
                continue

            if action == "cancel_hops":
                # /stop on a stopped macro. A start asked for since that stop keeps its own request.
                if run.value == 3:
                    gui.cancelHopRequests()
                continue

            if action != "enable":
                continue

            duration_seconds = command.get("duration_seconds")
            try:
                duration_seconds = float(duration_seconds) if duration_seconds is not None else None
            except (TypeError, ValueError):
                duration_seconds = None

            if not startStandbyKeepAwake():
                standbyState.active = False
                standbyState.deadline = 0.0
                logger.webhook("Macro Standby Failed", "Could not keep the computer awake.", "red", route_category="macro_status")
                continue

            standbyState.active = True
            standbyState.deadline = time.time() + duration_seconds if duration_seconds else 0.0
            status.value = "standby"
            try:
                if richPresenceManager is not None:
                    richPresenceManager.stop()
                    richPresenceManager = None
            except NameError:
                pass

            # Standby owns the shutdown instead of leaving run == 0 for the
            # normal supervisor path. That lets the main loop become a small
            # command/timer loop rather than continuing GUI and macro work.
            try:
                gui.stopAllTools()
            except Exception:
                pass
            if run.value != 3:
                sessionWatch.end()
                run.value = 0
                stopApp()
                noteStopped("Stopped")
                run.value = 3
                gui.setRunState(3)
            else:
                gui.cancelHopRequests()  # a start that timed out leaves its hop for a retry
                if stream.streaming and not stream.videoEnabled:
                    # Standby is a stopped state; close a report-only tunnel so it does not stay public.
                    stream.stop()
            # Standby is a stopped state: remove any virtual display the macro
            # was using, just as the normal stop path does.
            displaySession.close()
            nextRestartAt = 0.0
            # A tool finishes its step first, and with Roblox gone its clicks would land in whatever is behind it.
            gui.waitForToolsToStop()
            try:
                appManager.closeApp("Roblox")
            except RuntimeError as exc:
                terminal.warn(f"Could not close Roblox: {exc}")
            duration_text = "until disabled" if duration_seconds is None else f"for {duration_seconds / 60:g} minute(s)"
            logger.webhook(
                "Macro Standby Enabled",
                f"Roblox was closed and this Mac will stay awake {duration_text}.",
                "purple",
                route_category="macro_status",
            )

    def showMessageBox(title, text):
        # Native dialogs wait on a worker so Discord /close can still reach onExit.
        dialog = gevent.get_hub().threadpool.spawn(messageBox.msgBox, title, text)
        while not dialog.ready():
            if quitRequested:
                sys.exit(0)
            processStandbyCommands()
            eel.sleep(0.1)
        dialog.get()
        processStandbyCommands()

    def serviceWhileWaiting():
        if quitRequested:
            sys.exit(0)  # a quit must not wait behind a tool's step, as in showMessageBox
        processStandbyCommands()
        # Standby can acknowledge Stop and accept a new Start in the same poll.
        return not startCancelled and not standbyState.active and run.value == 1

    def showMessageBoxLater(title, text):
        """Show a native dialog without holding the app loop, so a refused start can be retried
        while the message is still on screen."""
        dialog = Thread(target=messageBox.msgBox, args=(title, text), daemon=True)
        dialog.start()
        return dialog

    # The launcher sets this when it restarts the macro after a crash or starts it on a schedule, so the
    # macro starts the way /start does instead of waiting for someone to press Start.
    if os.environ.get("FUZZY_AUTOSTART") == "1" and run.value == 3:
        run.value = 1
    claimedToolStarts = False  # set while a start pass holds the tools' input
    signInPendingShared = False  # the last sign-in wait copied into remoteState for /status
    toolRunningShared = False  # the same for a tool, which /players must not press Esc under
    taskShared = None  # the task whose start time /status shows

    while True:
        if claimedToolStarts:
            gui.releaseToolStarts()
            claimedToolStarts = False
        # Keep Eel responsive so GUI controls and hotkey recording checks can
        # complete. Standby still skips settings refresh and macro supervision.
        eel.sleep(1 if standbyState.active else 0.5)
        if quitRequested:
            sys.exit(0)

        current_time = time.time()
        pending = bool(signInPending.value)
        if pending != signInPendingShared:
            signInPendingShared = pending
            remoteState.signInPending = pending
        toolRunning = bool(gui.isAnyToolRunning())
        if toolRunning != toolRunningShared:
            toolRunningShared = toolRunning
            remoteState.toolRunning = toolRunning
        task = status.value
        if task not in ("paused", taskShared):  # the task goes on after a pause
            taskShared = task
            remoteState.taskStart = (task, current_time)
        processStandbyCommands()
        standby_active = standbyState.active

        # Standby has already stopped the macro. A stop hotkey can still assign
        # 0; acknowledge it here so subsequent start requests are accepted.
        if standby_active and run.value == 0:
            gui.cancelHopRequests()
            run.value = 3
            showRunState(3)

        if standby_active and standbyState.deadline and current_time >= standbyState.deadline:
            stopStandbyKeepAwake()
            standbyState.active = False
            standby_active = False
            standbyState.deadline = 0.0
            status.value = "idle_main_menu"
            logger.webhook("Macro Standby Ended", "The requested standby duration has ended. The macro remains stopped.", "orange", route_category="macro_status")

        # /start and the configured start hotkey both set run to 1. Let them
        # wake the normal supervisor without requiring a separate standby
        # toggle first.
        if standby_active and run.value == 1:
            stopStandbyKeepAwake()
            standbyState.active = False
            standby_active = False
            standbyState.deadline = 0.0
            status.value = "idle_main_menu"
            logger.webhook("Macro Standby Disabled", "Starting the macro.", "orange", route_category="macro_status")

        if standby_active:
            continue

        if current_time - last_gui_settings_load > gui_settings_cache_duration:
            gui_settings_cache = settingsManager.loadAllSettings()
            last_gui_settings_load = current_time
        setdat = gui_settings_cache
        session_end.applySettings(logger, setdat)
        processStreamControlCommands(setdat)

        if autoStopStartTime is not None and run.value in (2, 4, 6):
            latestAutoStopHours = parseAutoStopHours(setdat)
            if latestAutoStopHours != autoStopHours:
                autoStopHours = latestAutoStopHours
                autoStopDeadline = autoStopStartTime + (autoStopHours * 3600) if autoStopHours > 0 else None

            if autoStopDeadline is not None and current_time >= autoStopDeadline:
                logger.webhook(
                    "Macro Auto Stopped",
                    f"Stopped after {autoStopHours:g} hour{'s' if autoStopHours != 1 else ''}.",
                    "orange",
                    route_category="macro_status",
                    extra={"_stopAlert": True},
                )
                run.value = 0

        #discord bot. Restart it when the token changes or the process has died
        # Coerce to str: settings parser may turn digit-only values into ints
        currentDiscordBotToken = str(setdat.get("discord_bot_token") or "").strip()
        shouldRunDiscordBot = logModule.delivery_uses_bot_commands(setdat) and bool(currentDiscordBotToken)
        discordBotDead = discordBotProc is None or not discordBotProc.is_alive()
        # a bot that keeps dying (e.g. a bad token) is retried once a minute, not every tick
        retryDeadDiscordBot = discordBotDead and current_time - discordBotStartedAt >= 60
        currentDiscordCommandStyle = "prefix" if str(setdat.get("discord_command_style") or "").strip().lower() == "prefix" else "slash"
        if shouldRunDiscordBot and (currentDiscordBotToken != prevDiscordBotToken or currentDiscordCommandStyle != prevDiscordCommandStyle or retryDeadDiscordBot):
            # Keep discord.py out of the GUI process; only the bot process imports it.
            from modules.discord_bot.startBot import startDiscordBot
            if discordBotProc is not None and discordBotProc.is_alive():
                terminal.info("Discord bot token or command style changed, restarting the bot")
                discordBotProc.terminate()
                discordBotProc.join(timeout=2)
                if discordBotProc.is_alive():
                    killProcess(discordBotProc)
                    discordBotProc.join(timeout=1)
                keyboardModule.releaseShortcut()  # a /finditem in the bot may have been typing
            discordBotProc = multiprocessing.Process(target=startDiscordBot, args=(currentDiscordBotToken, run, status, skipTask, recentLogs, pin_requests, updateGUI, discordMessageQueue, planterCommandQueue, streamControlQueue, skipServer, standbyCommandQueue, standbyState, ssaCommand, currentDiscordCommandStyle, refreshTasks, playerListQueue, remoteState, beeCommand), kwargs={"logQueue": logQueue}, daemon=True)
            prevDiscordBotToken = currentDiscordBotToken
            prevDiscordCommandStyle = currentDiscordCommandStyle
            discordBotStartedAt = current_time
            discordBotProc.start()
            diagnostics.labelProcess(discordBotProc.pid, "discord bot")
        elif not shouldRunDiscordBot and discordBotProc is not None and discordBotProc.is_alive():
            terminal.info("Discord bot turned off, stopping it")
            discordBotProc.terminate()
            discordBotProc.join(timeout=2)
            if discordBotProc.is_alive():
                killProcess(discordBotProc)
                discordBotProc.join(timeout=1)
            keyboardModule.releaseShortcut()  # a /finditem in the bot may have been typing
            discordBotProc = None
            prevDiscordBotToken = None

        # Discord Rich Presence - Initialize and always show status
        discord_rp_enabled = setdat.get("discord_rich_presence", False)
        
        if richPresenceManager is None and discord_rp_enabled:
            richPresenceManager = RichPresenceManager(status, enabled=True, presence_value=presence, run_value=run)
            richPresenceManager.start()
            terminal.info("Discord Rich Presence started")
        elif richPresenceManager is not None:
            richPresenceManager.set_enabled(discord_rp_enabled)
            run_value = run.value
            if standby_active:
                if status.value != "standby":
                    status.value = "standby"
            elif run_value in (0, 3):  # Stopped
                # Clear any presence override and show "On main menu" when not running
                presence.value = ""
                if status.value != "idle_main_menu":
                    status.value = "idle_main_menu"
            elif run_value == 6:  # Paused
                if status.value != "paused":
                    statusBeforePause = status.value
                    status.value = "paused"
            elif status.value == "paused":
                # The macro only sets its status when it changes, and a rejoin's is needed below.
                status.value = statusBeforePause

        # Stream, Discord and presence operations can block while a hotkey changes run.
        run_value = run.value
        resumeHeld = False
        if prevRunState == 6 and run_value == 2 and virtual_display.active():
            try:
                virtual_display.state(wait=False)
            except virtual_display.DisplayStalled:
                resumeHeld = True # moving Roblox back would block the app until the helper answers
            except virtual_display.DisplayError:
                pass # the resume below reports it
        if run_value != prevRunState and not resumeHeld:
            # Check for resume (transition from paused to running)
            if prevRunState == 6 and run_value == 2:
                try:
                    if virtual_display.active() or not signInPending.value:
                        appManager.openApp("Roblox")
                except Exception:
                    pass
                if virtual_display.active():
                    # Stop or Pause must end a wait on a stalled helper.
                    def interrupted():
                        gevent.sleep(0.01) # the app window's buttons are only handled when gevent gets to run
                        return run.value != 2
                    try:
                        # Moves Roblox back onto the virtual display it left on pause.
                        virtual_display.prepare_window(interrupted)
                        virtual_display.command("show", cancelled=interrupted)
                    except virtual_display.DisplayWaitStopped:
                        continue # handled on the next pass
                    except virtual_display.DisplayError as error:
                        logger.webhook("Virtual Display Error", str(error), "red")
                        run.value = 0
                        continue
                hidePending = False # only now: a resume ended early still has to hide
                if run.value == 2:
                    logger.webhook("Macro Resumed", "Fuzzy Macro", "bright green", route_category="macro_status")
            # Check for pause (transition from running to paused)
            elif prevRunState == 2 and run_value == 6:
                keyboardModule.releaseMovement()
                mouse.mouseUp()
                hidePending = True
                if run.value == 6:
                    logger.webhook("Macro Paused", "Use F2 or /resume to continue", "orange", route_category="macro_status")

            # Remember the transition we handled, but display the latest request
            # if another command arrived while the window was moving.
            prevRunState = run_value
            showRunState(run.value)
            run_value = run.value

        # The bundled helper only implements prepare/hide/show/quit; sending release is answered with
        # "Unknown helper command.", which stops the macro, so a pause hides the preview instead.
        # Retried here rather than waited on. A resume drops it, once it is no longer held by a stall.
        if hidePending and run.value == 6 and virtual_display.active():
            try:
                hidePending = virtual_display.command("hide", wait=False) is False
            except virtual_display.DisplayError as error:
                hidePending = False
                logger.webhook("Virtual Display Error", str(error), "red")
                run.value = 0
                run_value = 0

        if run_value == 1:
            # Take the tools' input before asking them to stop: a tool start that already passed
            # its own check must finish first, and none may start while the macro is about to own
            # Roblox. It is given back at the top of the next pass.
            startCancelled = False
            remoteState.waitingTool = True
            claimedToolStarts = gui.claimToolStarts(service=serviceWhileWaiting)
            toolsStopped = False
            if claimedToolStarts:
                # Discord and Alt Sync can request a start beside a tool. A stop only asks its
                # worker to finish; it can still send input until the current step ends.
                gui.stopAllTools()
                toolsStopped = gui.waitForToolsToStop(service=serviceWhileWaiting)
            remoteState.waitingTool = False
            # A shutdown queued on the last poll wins even if the claim or worker wait timed out.
            if not serviceWhileWaiting():
                continue
            if not toolsStopped:
                text = "A tool is still finishing its current step and has not stopped yet.\n\nThe macro was not started, so it cannot fight the tool over Roblox. Start it again once the tool has stopped."
                reportStopped(f"Tool Still Running: {text}")
                logger.webhook("Tool Still Running", text, "red", route_category="system")
                showMessageBoxLater(title="Tool Still Running", text=text)
                continue
            # Taken only now, so a start the wait refused leaves a requested hop for the next one.
            # Server Hop runs as a night hop with options, so it shares that mode's behaviour.
            serverHopRun = gui.takeServerHopRequest()
            nightHopRun = gui.takeNightHopRequest() or bool(serverHopRun)
            disconnectDetected = False
            robloxClosedRestarts = 0
            missingPerms = missingPermissions()
            if missingPerms:
                names = " and ".join(missingPerms)
                text = f"Terminal does not have the {names} permission. The macro cannot see or click anything without it.\n\nTo fix it, go to System Settings -> Privacy & Security -> {names}, add and enable Terminal in each, then restart Terminal and the macro."
                if "Accessibility" in missingPerms:
                    text += "\n\nOn macOS 27 to 27.2, Accessibility is called Device Control and Data Access. On macOS 27.3 and later, allow Terminal under System & App Protection Override instead: add Terminal there, then add Roblox.app in its sheet and set it to Always."
                text += guide("setup/terminal-permissions")
                # Sent like the warnings below, not shown as a dialog: a dialog waits for a click at the Mac,
                # so a /start from Discord could not finish and /stop was not acted on while it was up.
                logger.webhook("Missing Permission", text, "red", route_category="system")
                reportStopped(f"Missing Permission: {text}")
                continue
            if robloxRunsAsAdmin():
                text = ("Roblox is running as administrator, so Windows ignores the macro's clicks and keys.\n\n"
                        "Close Roblox and start the macro again. If you always run Roblox as administrator, "
                        "right-click run_macro.bat and choose Run as administrator.")
                logger.webhook("Roblox Runs As Administrator", text, "red", route_category="system")
                reportStopped(f"Roblox Runs As Administrator: {text}")
                continue
            try:
                # only macOS has the virtual display; a profile from a Mac must not block Start elsewhere
                if sys.platform == "darwin" and setdat.get("use_1080p_virtual_display", False):
                    displaySession.start(setdat.get("virtual_display_resolution", virtual_display.DEFAULT_SIZE))
                else:
                    displaySession.close()
                screenData.setScreenData()
                screenInfo = screenData.getScreenData()
            except Exception as error:
                release_inputs()
                # Sent without a dialog for the same reason as the permission message above.
                logger.webhook("Virtual Display Error", str(error), "red", route_category="system")
                reportStopped(f"Virtual Display Error: {error}")
                continue
            from modules.reports.hourly import HourlyReport
            HourlyReport().resetAllStats()
            from modules.reports import statistics
            statistics.startSession()
            if setdat.get("enable_stream", False):
                startStreamIfNeeded(setdat)

            terminal.info("Starting the macro")
            #check if user enabled color-based field drift compensation but sprinkler is not supreme saturator
            #skip when using AI sprinkler model (works with any sprinkler)
            fieldSettings = settingsManager.loadFields()
            useAiDriftComp = setdat.get("use_sprinkler_model_for_drift_compensation", False)
            if not useAiDriftComp:
                for field, fs in gather_entries(setdat, fieldSettings):
                    if fs.get("field_drift_compensation", False) and setdat.get("sprinkler_type") != "saturator":
                        # Sent like the settings warning, not shown as a dialog: a dialog waits for a click at the
                        # Mac, so a /start from Discord could not finish while it was up.
                        logger.webhook(
                            "Field Drift Compensation",
                            f"You have Field Drift Compensation enabled for {field} field, but you do not have "
                            "Supreme Saturator as your sprinkler type in configs.\n"
                            "Color-based Field Drift Compensation requires the Supreme Saturator.\n"
                            "Enable 'Use Sprinkler Model For Field Drift Compensation' in Config to use AI detection "
                            "with any sprinkler, or disable field drift compensation if you do not have the Supreme Saturator.",
                            "orange",
                            route_category="system",
                        )
                        break
            if sys.platform == "win32":
                appManager.noteOpenRoblox()
            warnAboutSettings(logger, setdat, fieldSettings, hop_only=nightHopRun) #also Server Hop
            #check if blender is enabled but there are no items to craft
            validBlender = not setdat["blender_enable"] #valid blender set to false if blender is enabled, else its true since blender is disabled
            for i in range(1, setdat["blender_slots"] + 1):
                if setdat[f"blender_item_{i}"] != "none" and (setdat[f"blender_repeat_{i}"] or setdat[f"blender_repeat_inf_{i}"]):
                    validBlender = True
            if not validBlender:
                logger.webhook(
                    "Blender",
                    "You have blender enabled, but there are no more items left to craft.\n"
                    "Check the 'repeat' setting on your blender items and reset blender data.",
                    "orange",
                    route_category="system",
                )
            if run.value != 1 or standbyState.active or startCancelled:
                # Stop or Standby arrived while the warnings were sent. Standby closed the display and stream,
                # so a /start that followed starts over at the top of the loop, which wakes standby first.
                continue
            host_sync(setdat, logger).cancel()  # the macro takes over the alts, so drop a Stop restart still waiting
            #macro proc; the Tools tab asks for a one-off night-hop run, which the macro process reads from the environment
            if nightHopRun:
                sessionWatch.end()  # a slow Stop can leave the last session's helper, and this run has no report
                os.environ["FUZZY_NIGHT_HOP"] = "1"
            else:
                os.environ.pop("FUZZY_NIGHT_HOP", None)
            if serverHopRun:
                os.environ["FUZZY_SERVER_HOP"] = json.dumps(serverHopRun)
            else:
                os.environ.pop("FUZZY_SERVER_HOP", None)
            macroProc = startMacroProcess()
            macroProcStartedAt = time.time()
            nextRestartAt = 0.0
            crashRestartCount = 0
            if not nightHopRun:
                try:
                    sessionWatch.begin()
                except OSError as error:
                    terminal.warn(f"A force quit won't send the session report: {error}")

            macro_version = settingsManager.getMacroVersion()
            macro_mode = "server_hop" if serverHopRun else "night" if nightHopRun else str(setdat.get("macro_mode", "normal") or "normal").strip().lower()
            mode_names = {
                "normal": "Normal Mode",
                "alt": "Alt Mode",
                "field": "Field Mode",
                "quest": "Quest Mode",
                "bug": "Bug Run Mode",
                "boost": "Boost Mode",
                "resources": "Resources Mode",
                "night": "Night Hop",
                "server_hop": "Server Hop",
            }
            start_details = [
                f"Fuzzy Macro v{macro_version}",
                f"Mode: {mode_names.get(macro_mode, macro_mode.title())}",
            ]
            if macro_mode == "alt":
                if setdat.get("alt_mode_field_pending", False):
                    active_alt_field = str(setdat.get("alt_mode_field") or "").strip()
                    start_details.append(f"Alt Field: {active_alt_field.title() or 'Waiting for Host'}")
                else:
                    start_details.append("Alt Field: Waiting for Host")
            if sys.platform == "win32":
                getWindowSize("roblox roblox") # looks up the scale again, which can have changed since the last run
            scale = windows_scale.current()
            start_details.append(f'Display: {screenInfo["display_type"]}, {screenInfo["screen_width"]}x{screenInfo["screen_height"]}'
                                 + (f", {round(scale * 100)}% scale" if scale != 1.0 else ""))
            logger.webhook("Macro Started", "\n".join(start_details), "purple", route_category="macro_status")
            autoStopStartTime = remoteState.startedAt = time.time()
            autoStopHours = parseAutoStopHours(setdat)
            autoStopDeadline = autoStopStartTime + (autoStopHours * 3600) if autoStopHours > 0 else None
            # the last run's pop-up pause must not outlast it
            disconnectPopupIgnoredUntil = 0
            # a Stop pressed while the warnings above were sent is handled on the next tick
            if run.value == 1:
                run.value = 2
                showRunState(2)
                try:
                    gui.startAlarmsWithMacro()
                except Exception as error:
                    terminal.warn(f"Could not start alarms with the macro: {error}")
                try:
                    gui.hideOnRun()
                except Exception as error:
                    terminal.warn(f"Could not hide the window on run: {error!r}")
        elif run_value == 0:
            had_macro_proc = bool(macroProc)
            autoStopStartTime = None
            autoStopDeadline = None
            autoStopHours = 0.0

            # Stop macro/tools and release all inputs first.
            showRunState(0)

            try:
                if had_macro_proc:
                    try:
                        logger.webhook("Macro Stopped", "Fuzzy Macro", "red", route_category="macro_status")
                        if setdat.get("macro_mode", "normal") != "alt":
                            host_sync(setdat, logger).initialize_alts(stop_pending=True)
                    except Exception:
                        pass  # logging or alt sync must not keep the macro running
                try:
                    gui.stopAllTools()
                except Exception:
                    pass

                stopApp(keepReport=True)
                macroProcStartedAt = 0.0
                nextRestartAt = 0.0
                crashRestartCount = 0
                # Closing the helper moves Roblox back to the user's screen and removes the virtual display.
                displaySession.close()
            except Exception:
                # A cleanup step failing must not leave the GUI on "Stopping..." forever.
                terminal.exception("Could not stop the macro cleanly")
                try:
                    if macroProc and macroProc.is_alive():
                        killProcess(macroProc)
                        keyboardModule.releaseShortcut()
                except Exception:
                    pass
            finally:
                # A forced Stop can skip the worker's task cleanup. Retire both
                # values before Start is accepted again, even during final reporting.
                try:
                    presence.value = ""
                    status.value = ""  # Discord's /status would keep showing the last task
                except (EOFError, OSError) as error:
                    terminal.warn(f"Could not clear stopped macro activity: {error}")
                reportStopped("Stopped")

            # Standby is an intentional low-power transition, not a completed
            # farming session, so do not generate a final report for it.
            if not had_macro_proc or standbyState.active or nightHopRun:
                sessionWatch.end()
                continue

            # Generate and send final report AFTER stopping inputs
            botWasUp = botCanSend()
            session_end.sendSessionReport(logger, setdat, time.time())
            sessionWatch.active = False
            # The helper stays while the report may still be waiting, so /close or a kill can't lose it.
            if finishDiscordMessages(10) and botCanSend() == botWasUp:
                sessionWatch.end()
        # a macro that is already stopping itself is left to finish
        elif run_value == 4 or (run_value == 2 and disconnectDetected and not (macroProc and macroProc.pid == stoppingPid.value)): #disconnected
            if macroProc and macroProc.is_alive():
                killProcess(macroProc)
                macroProc.join(timeout=2)
                if macroProc.is_alive():
                    continue  # Keep supervising this child before starting a replacement.
                keyboardModule.releaseShortcut()
            if disconnectDetected:
                # The supervisor owns mid-session disconnect detection; persist the
                # count after the macro process stops and before its replacement starts.
                try:
                    from modules.reports.hourly import HourlyReport
                    report = HourlyReport()
                    report.loadHourlyReportData()
                    report.addHourlyStat("disconnects", 1)
                    report.saveHourlyReportData()
                except Exception as exc:
                    terminal.warn(f"Could not record disconnect in report stats: {exc}")
                disconnectDetected = False
            logger.webhook("","Disconnected", "red", "screen", ping_category="ping_disconnects")
            #release held input before Roblox quits, otherwise WindowServer can hang on the orphaned gesture
            keyboardModule.releaseMovement()
            mouse.mouseUp()
            time.sleep(0.2)
            try:
                # Roblox may have been reopened since it was seen closed; /rejoin still closes it.
                if run_value == 4 or not robloxConfirmedClosed:
                    appManager.closeApp("Roblox")
                # Closing can take 15 seconds, so the pause starts once Roblox is gone.
                disconnectPopupIgnoredUntil = time.time() + 120
            except RuntimeError as exc:
                terminal.warn(f"Could not close Roblox: {exc}")
                # The old pop-up is still up, so check for it again instead of waiting out the pause.
                disconnectPopupIgnoredUntil = 0
            # Stop can arrive while Roblox is closing. A paused reconnect (6)
            # is not a cancellation: it still needs a replacement process so
            # /resume has something to resume.
            if run.value in (0, 3):
                continue
            macroProc = startMacroProcess()
            macroProcStartedAt = time.time()
            nextRestartAt = 0.0
            crashRestartCount = 0
            # a Stop pressed while the replacement is starting is handled on the next tick
            if run.value == 4:
                run.value = 2
                showRunState(2)
        # Note: run.value == 6 (paused) is handled in the macro process loop - it waits for resume
        
        displayStalled = False
        if not (virtual_display.active() and run.value in (2, 6)):
            displayCheck = None
        elif displayCheck:
            displayStalled = True
            checkedProc, checkThread, closed, displayError = displayCheck
            if not checkThread.is_alive():
                displayCheck = None
                # A replacement started meanwhile has nothing to do with this error.
                if checkedProc is macroProc:
                    if closed != [True]:
                        # A rejoin can reopen Roblox before the check ends, so only an error still there stops it.
                        try:
                            virtual_display.state(wait=False)
                        except virtual_display.DisplayStalled:
                            pass # the next pass handles it
                        except virtual_display.DisplayError as error:
                            logger.webhook("Virtual Display Error", str(error), "red")
                            run.value = 0
                    # A rejoin reopens Roblox itself, so its failed attempts don't count as restarts.
                    elif run.value == 2 and (statusBeforePause if status.value == "paused" else status.value) != "rejoining":
                        rejoinAfterRobloxClosed()
        else:
            displayError = None
            try:
                virtual_display.state(wait=False)
            except virtual_display.DisplayStalled as error:
                # Waiting here would hold up Stop and Pause. A helper that has exited can't recover.
                displayStalled = True
                if displaySession.process and displaySession.process.poll() is not None:
                    displayError = error
            except virtual_display.DisplayError as error:
                displayError = error
            if displayError:
                release_inputs()
                displayStalled = True
                # Finding out whether Roblox closed takes seconds, so Stop and Pause stay live meanwhile.
                closed = []
                checkThread = Thread(target=lambda result=closed: result.append(virtual_display.roblox_closed()), daemon=True)
                checkThread.start()
                displayCheck = (macroProc, checkThread, closed, str(displayError))

        # Check for crash (non-zero exitcodes). This must be independent of the
        # display health check above: the helper is owned by this process and can
        # stay healthy after the macro child dies.
        # The dead process stays assigned until the scheduled restart so Stop,
        # Pause and standby keep seeing a running session during the backoff.
        # The restart itself is a deadline checked on later ticks; blocking here
        # would hold up the logQueue, /standby and auto-stop handling.
        if run.value == 2 and macroProc and not macroProc.is_alive() and macroProc.exitcode == virtual_display.ROBLOX_CLOSED_EXIT:
            rejoinAfterRobloxClosed()
        elif run.value == 2 and macroProc and not macroProc.is_alive() and macroProc.exitcode:
            if nextRestartAt == 0.0:
                extra = ""
                if macroProc.exitcode < 0:
                    signum = -macroProc.exitcode
                    try:
                        signame = signal.Signals(signum).name
                    except ValueError:
                        signame = str(signum)
                    extra = f" (terminated by signal {signame})"
                terminal.error(f"The macro stopped unexpectedly after {terminal.duration(time.time() - macroProcStartedAt)}: exit code {macroProc.exitcode}{extra}")
                # a macro that froze leaves the stacks of every thread here (see controls/sleep.py)
                hangDesc = ""
                hangPath = settingsManager.getUserDataPath(HANG_FILE)
                if os.path.exists(hangPath):
                    with open(hangPath) as f:
                        hangTrace = f.read()
                    open(hangPath, "w").close()
                    if hangTrace.strip():
                        terminal.error("The macro froze. What each of its threads was doing:", details=hangTrace)
                        logModule.logHang(hangTrace)
                        hangDesc = "\nThe macro froze, restarting.\n```\n" + summarize_hang(hangTrace) + "\n```"
                logger.webhook("","Macro Crashed{0}{1}".format(extra, hangDesc), "red", "screen", ping_category="ping_critical_errors",
                               appLog=("Macro crashed", f"It {'froze' if hangDesc else 'closed unexpectedly'} after {terminal.duration(time.time() - macroProcStartedAt)}. Details are in errors.log (Config tab, Open Log Folder)."))
                macroProc.join()
                release_inputs()
                keyboardModule.releaseShortcut()
                time.sleep(0.2)
                elapsedSinceStart = time.time() - macroProcStartedAt if macroProcStartedAt else 0
                if elapsedSinceStart >= CRASH_STARTUP_WINDOW_SECONDS:
                    crashRestartCount = 0
                crashRestartCount += 1
                if crashRestartCount > len(CRASH_RESTART_DELAYS):
                    terminal.warn(f"Macro crashed {crashRestartCount} times in a row; automatic restarts stopped.")
                    stopRestarting(f"Macro stopped after {crashRestartCount} rapid crashes. Check the error log before starting again.",
                                   "macro stopped after repeated crashes")
                else:
                    restartDelay = getCrashRestartDelay(crashRestartCount)
                    terminal.info(f"Restarting macro in {restartDelay}s (crash {crashRestartCount}/{len(CRASH_RESTART_DELAYS)})")
                    app_log.tell("Restarting", f"The macro starts again in {restartDelay} seconds (try {crashRestartCount} of {len(CRASH_RESTART_DELAYS)}).", "orange")
                    nextRestartAt = time.time() + restartDelay
            elif time.time() >= nextRestartAt:
                nextRestartAt = 0.0
                appManager.openApp("Roblox")
                macroProc = startMacroProcess()
                macroProcStartedAt = time.time()

        #show every log message queued since the last tick
        while not logQueue.empty():
            logData = logQueue.get()
            if logRepeats.skip(logData):
                continue
            recentLogs.append({key: logData[key] for key in ("time", "title", "desc", "color")})
            gui.log(logData["time"], f"{logData['title']}<br>{logData['desc']}", logData["color"])
            terminal.appLog(logData)
        # keep only the last 100 entries for the discord bot
        if len(recentLogs) > 100:
            try:
                recentLogs[:] = recentLogs[-100:]
            except Exception:
                pass  # the manager process may be shutting down
        
        if updateGUI.value:
            # Eel yields during a refresh. Don't clear a profile or task update that
            # arrived while the frontend was still loading the previous one.
            updateGUI.value = 0
            refreshTasks.clear()  # The full refresh already includes loadTasks.
            gui.updateGUI()
            last_task_refresh = time.monotonic()
        elif refreshTasks.is_set() or (
            run_value in (2, 6) and setdat.get("macro_mode", "normal") == "normal"
            and setdat.get("planters_mode") in (1, 2, "1", "2")
            and time.monotonic() - last_task_refresh >= 60
        ):
            # Home renders harvest times in minutes. Reconcile them without
            # replacing unsaved edits on the active tab, even for a Discord reset.
            refreshTasks.clear()
            eel.loadTasks()
            last_task_refresh = time.monotonic()
        
        # Only read the screen once a macro process is actually running; during a
        # crash backoff Roblox may be gone and the pending restart owns the window.
        if run.value == 2 and macroProc and macroProc.is_alive() and time.time() > disconnectCheckAt and not displayStalled:
            # checking every few seconds is enough to catch a disconnect
            disconnectCheckAt = time.time() + 5
            disconnected = False
            robloxExited = False
            # A rejoin reads the pop-ups it gets itself, and can wait minutes with one open.
            # A resume since the presence update above leaves the status on "paused" until the next tick.
            rejoining = (statusBeforePause if status.value == "paused" else status.value) == "rejoining"
            if time.time() > disconnectPopupIgnoredUntil and not rejoining:
                img = adjustImage("./images/menu", "disconnect", screenInfo["display_type"])
                try:
                    wmx, wmy, wmw, wmh = getWindowSize("roblox roblox")
                    disconnected = locateImageOnScreen(img, wmx+wmw/3, wmy+wmh/2.8, wmw/2.3, wmh/5, 0.7, prescreen=True)
                except virtual_display.DisplayError:
                    # Roblox has no window on the virtual display yet (starting or rejoining).
                    # A failing display is stopped by the display check above.
                    pass
            # Closing Roblox on Windows shows no pop-up, and the macro kept sending keys to other windows for
            # almost three minutes. A rejoin closes Roblox itself, and a new macro may not have opened it yet.
            # It runs during the pop-up's 2 minute pause, since only the replacement macro's own window counts.
            # macOS has no pop-up either when Roblox crashes or is quit, so it checks for the process instead.
            if sys.platform in ("win32", "darwin"):
                robloxOpen = appManager.hasRobloxWindow() if sys.platform == "win32" else isRobloxPlayerRunningMac()
                # A launch that fails stays "rejoining", so only a macro that got into the game clears the count.
                robloxPlayingChecks = robloxPlayingChecks + 1 if robloxOpen and not rejoining else 0
                if robloxPlayingChecks >= 12: #about a minute
                    robloxClosedRestarts = 0
                if robloxOpen:
                    robloxWindowSeenBy, robloxWindowMisses = macroProc, 0
                elif robloxWindowSeenBy is macroProc and not rejoining:
                    robloxWindowMisses += 1
                    if robloxWindowMisses >= 2:
                        robloxWindowSeenBy = None
                        # On the virtual display an exited macOS process has nothing to close, and its restarts
                        # are limited. Elsewhere it is an ordinary disconnect.
                        if sys.platform == "darwin" and virtual_display.active():
                            robloxExited = True
                        else:
                            disconnected = True
            if disconnected or robloxExited:
                terminal.warn("Roblox disconnected or closed, rejoining")
                if robloxExited:
                    rejoinAfterRobloxClosed()
                else:
                    disconnectDetected = True
                # Keep the detection local so it cannot overwrite a concurrent Stop.
                disconnectPopupIgnoredUntil = time.time() + 120
