"""The lock that keeps two passes from writing idmap.ldb at once."""

from __future__ import annotations

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


# Holds the module's exclusive lock for the duration of the block, waiting for a
# pass already running, so the service and a replicator never write at once.
@contextmanager
def exclusive(path: Path) -> Iterator[None]:
    with open(path, "a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
