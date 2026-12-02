"""Optional per-page progress hook for the upload screen. Readers call page(); nothing happens unless a
listener is set, so the CLI and the tests are unaffected."""
from __future__ import annotations

import threading

_local = threading.local()


def listen(cb) -> None:
    """cb(page_no, total) for readers running on this thread; None to stop."""
    _local.cb = cb


def page(page_no: int, total: int) -> None:
    cb = getattr(_local, "cb", None)
    if cb:
        cb(page_no, total)
