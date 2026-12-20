"""Thread-local mss sessions so hot-path grabs skip create/teardown every frame."""
import threading

import mss

_local = threading.local()


def get_mss(with_cursor=False):
    """Return a process-wide, thread-local mss instance.

    mss is not safe to share across threads; each thread keeps its own session.
    with_cursor=True uses a separate session so cursorless grabs stay cursorless.
    """
    attr = "_sct_cursor" if with_cursor else "_sct"
    session = getattr(_local, attr, None)
    if session is None:
        session = mss.mss(with_cursor=with_cursor) if with_cursor else mss.mss()
        setattr(_local, attr, session)
    return session
