"""Thread-local mss sessions so hot-path grabs skip create/teardown every frame."""
import sys
import threading

import mss

from modules.screen import capture_timing

WAYLAND = False
if sys.platform.startswith("linux"):
    from modules.screen import linux_screen
    WAYLAND = linux_screen.is_wayland()

_local = threading.local()


def _release_windows_handles(session, handles):
    """Free the GDI handles that mss before 10.2 keeps in its own threading.local."""
    if handles.get("bmp"):
        session.gdi32.DeleteObject(handles["bmp"])
        handles["bmp"] = None
    if handles.get("memdc"):
        session.gdi32.DeleteDC(handles["memdc"])
        handles["memdc"] = None
    if handles.get("srcdc"):
        session.user32.ReleaseDC(0, handles["srcdc"])
        handles["srcdc"] = None


def _release_linux_handles(session, handles):
    """Close the X connection that mss keeps in its own threading.local. mss's close() would also put back the X
    error handler for the whole process, and the default one ends the macro on any error in another thread."""
    display, handles["display"] = handles.get("display"), None
    if display:
        session.xlib.XCloseDisplay(display)


class _OwnedSession:
    """Closes a thread's mss session when that thread exits.

    mss has no __del__, and on Windows close() calls ReleaseDC, which must run on the thread that
    opened the session. CPython clears a finished thread's threading.local values on that thread,
    so __del__ normally runs there. At interpreter shutdown a daemon thread's values can be cleared
    from the main thread while the daemon still holds the session lock mid-grab, so skip closing
    from any other thread or while finalizing; the process is exiting anyway.

    On Windows, mss before 10.2 keeps its GDI handles in its own threading.local, and on Linux its X
    connection. That is cleared along with ours when the thread exits, so its close() can no longer find them. Keep this
    thread's handle dict and release from it instead.
    """

    __slots__ = ("session", "owner", "handles")

    def __init__(self, session):
        self.session = session
        self.owner = threading.get_ident()
        handles = getattr(session, "_handles", None)
        self.handles = handles.__dict__ if isinstance(handles, threading.local) else None

    def __del__(self):
        self.close()

    def close(self):
        session, self.session = self.session, None
        if session is None or sys.is_finalizing() or threading.get_ident() != self.owner:
            return
        try:
            if self.handles is not None and sys.platform.startswith("linux"):
                _release_linux_handles(session, self.handles)
            elif self.handles is not None:
                _release_windows_handles(session, self.handles)
            else:
                session.close()
        except Exception:
            # The thread is exiting; a failed release has no caller to report it to.
            return


def new_mss(**options):
    """mss.mss() whose grabs diagnostics can time. Open every session through here or get_mss()."""
    session = linux_screen.ScreenShareSession(**options) if WAYLAND else mss.mss(**options)
    # Set on the class: newer mss sessions use __slots__ and refuse an instance attribute.
    cls = type(session)
    grab = getattr(cls, "grab", None)
    if grab is not None and not getattr(grab, "timesCaptures", False):
        cls.grab = capture_timing.timed("screenshot", grab)
    return session


def grab_untimed(region):
    """A grab with this thread's session that diagnostics leave out, for measuring captures."""
    session = get_mss()
    grab = type(session).grab
    return getattr(grab, "__wrapped__", grab)(session, region)


def get_mss():
    """This thread's mss session, created on first use and closed when the thread exits."""
    owned = getattr(_local, "_sct", None)
    if owned is None:
        owned = _local._sct = _OwnedSession(new_mss())
    return owned.session


def primary_monitor(monitors):
    """Return the primary monitor at (0, 0), falling back to the first individual monitor."""
    individual = monitors[1:] if len(monitors) > 1 else monitors
    for mon in individual:
        if mon.get("left") == 0 and mon.get("top") == 0:
            return mon
    return individual[0]
