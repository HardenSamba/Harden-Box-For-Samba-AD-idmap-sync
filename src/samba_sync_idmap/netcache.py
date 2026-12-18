"""Deleting entries from Samba's cache with net cache del."""

from __future__ import annotations

import subprocess
from collections.abc import Callable

NET = "/usr/bin/net"
Runner = Callable[[list[str]], int]


# Runs one command and returns its exit status, without raising.
def run(command: list[str]) -> int:
    return subprocess.run(command, check=False, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode


# Deletes each key from Samba's cache and returns how many deletions ran. A key
# that is not cached makes net fail, which is not an error here.
def invalidate(keys: list[str], runner: Runner = run) -> int:
    for key in keys:
        runner([NET, "cache", "del", key])
    return len(keys)
