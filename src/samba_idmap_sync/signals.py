"""The service's signals: SIGHUP cuts a wait short, SIGTERM stops the loop."""

from __future__ import annotations

import os
import select
import signal
from types import FrameType

from samba_idmap_sync.children import Stopping


# Stops the loop wherever it is, by raising Stopping.
def stop(number: int, frame: FrameType | None) -> None:
    raise Stopping(signal.Signals(number).name)


# Does nothing: the wakeup pipe is what ends the wait.
def ignore(number: int, frame: FrameType | None) -> None:
    return None


# Installs the handlers and a wakeup pipe every signal writes to, and returns the
# pipe's reading end.
def install() -> int:
    reader, writer = os.pipe()
    os.set_blocking(reader, False)
    os.set_blocking(writer, False)
    signal.set_wakeup_fd(writer)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGHUP, ignore)
    return reader


# Waits for the given time, or until a signal arrives, and empties the pipe.
# Returns True when a signal ended the wait.
def wait(reader: int, seconds: float) -> bool:
    ready, _, _ = select.select([reader], [], [], seconds)
    try:
        while os.read(reader, 512):
            pass
    except BlockingIOError:
        pass
    return bool(ready)
