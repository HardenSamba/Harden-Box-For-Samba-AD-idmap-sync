"""Deleting entries from Samba's cache with net cache del."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

NET = "/usr/bin/net"
Runner = Callable[[list[str]], int]


# Runs one command and returns its exit status, without raising on failure.
def run(command: list[str]) -> int:
    return subprocess.run(command, check=False, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode


# True when net can be run and can write Samba's cache. Checked before anything is
# written: net fails the same way for a cache it cannot open and for an absent key,
# so a deletion run without write access would look like one that had succeeded.
def available(gencache: Path) -> bool:
    return os.access(NET, os.X_OK) and (not gencache.exists()
                                        or os.access(gencache, os.R_OK | os.W_OK))


# Deletes each key from Samba's cache and returns the keys still cached. net
# answers the same failure for a key that is not cached and for one it could not
# delete, so a failed deletion is told apart by asking whether the key is still there.
def invalidate(keys: list[str], runner: Runner | None = None) -> list[str]:
    call = runner or run
    return [key for key in keys if call([NET, "cache", "del", key]) != 0
            and call([NET, "cache", "get", key]) == 0]
