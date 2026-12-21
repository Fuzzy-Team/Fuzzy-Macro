"""Thread-local mss sessions so hot-path grabs skip create/teardown every frame."""
import sys
import threading

import mss

_local = threading.local()


class _OwnedSession:
    """Closes a thread's mss session when that thread exits.

    mss has no __del__, and on Windows close() calls ReleaseDC, which must run on the thread that
    opened the session. CPython clears a finished thread's threading.local values on that thread,
    so __del__ normally runs there. At interpreter shutdown a daemon thread's values can be cleared
    from the main thread while the daemon still holds the session lock mid-grab, so skip closing
    from any other thread or while finalizing; the process is exiting anyway.
    """

    __slots__ = ("session", "owner")

    def __init__(self, session):
        self.session = session
        self.owner = threading.get_ident()

    def __del__(self):
        self.close()

    def close(self):
        session, self.session = self.session, None
        if session is None or sys.is_finalizing() or threading.get_ident() != self.owner:
            return
        try:
            session.close()
        except Exception:
            # The thread is exiting; a failed release has no caller to report it to.
            return


def get_mss(with_cursor=False):
    """This thread's mss session, created on first use and closed when the thread exits.

    with_cursor=True uses a separate session so cursorless grabs stay cursorless.
    """
    attr = "_sct_cursor" if with_cursor else "_sct"
    owned = getattr(_local, attr, None)
    if owned is None:
        owned = _OwnedSession(mss.mss(with_cursor=True) if with_cursor else mss.mss())
        setattr(_local, attr, owned)
    return owned.session
