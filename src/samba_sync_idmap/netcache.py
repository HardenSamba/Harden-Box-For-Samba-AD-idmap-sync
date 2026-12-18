"""Deleting entries from Samba's cache with net cache del."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable

NET = "/usr/bin/net"
Runner = Callable[[list[str]], int]


# Runs one command and returns its exit status, without raising on failure.
def run(command: list[str]) -> int:
    return subprocess.run(command, check=False, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode


# True when net can be run, checked before a pass commits anything.
def available() -> bool:
    return os.access(NET, os.X_OK)


# Deletes each key from Samba's cache and returns how many deletions ran. net
# answers the same failure for a key that is not cached and for one it could not
# delete, so its status is not read; a pass records its keys until this has run.
def invalidate(keys: list[str], runner: Runner | None = None) -> int:
    for key in keys:
        (runner or run)([NET, "cache", "del", key])
    return len(keys)
