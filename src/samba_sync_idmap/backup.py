"""The copy of idmap.ldb kept before the module first writes it."""

from __future__ import annotations

import subprocess
from pathlib import Path

from samba_sync_idmap import durable
from samba_sync_idmap.errors import SyncError

SUFFIX = ".before-samba-sync-idmap"
CP = "/usr/bin/cp"


# Copies the file in a child process. tdb holds the transaction's locks as POSIX
# locks of this process, and opening then closing the database file here would
# release them all, letting other writers in.
def copy_in_child(source: Path, target: Path) -> None:
    result = subprocess.run([CP, "--", str(source), str(target)], check=False,
                            stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise SyncError(f"cannot copy {source} to {target}: {result.stderr.strip()}")


# Copies the database into the directory unless a complete copy is already there,
# and returns the copy made, if any. Called inside the pass's transaction, which
# keeps every other writer out, so the copy is the state the pass starts from.
def first_copy(source: Path, directory: Path) -> Path | None:
    target = directory / f"{source.name}{SUFFIX}"
    if target.exists():
        return None
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.partial")
    copy_in_child(source, partial)
    durable.publish(partial, target)
    return target
