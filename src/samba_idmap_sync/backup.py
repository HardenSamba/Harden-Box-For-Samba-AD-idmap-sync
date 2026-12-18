"""The copy of idmap.ldb kept before the module first writes it."""

from __future__ import annotations

import subprocess
from pathlib import Path

from samba_idmap_sync import durable
from samba_idmap_sync.errors import SyncError

SUFFIX = ".before-samba-idmap-sync"
CP = "/usr/bin/cp"


# Copies the file in a child process. tdb holds the transaction's locks as POSIX
# locks of this process, and opening then closing the database file here would
# release them all, letting other writers in.
def copy_in_child(source: Path, target: Path) -> None:
    result = subprocess.run([CP, "--", str(source), str(target)], check=False,
                            stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise SyncError(f"cannot copy {source} to {target}: {result.stderr.strip()}")


# Copies the database unless a complete copy under this controller's identity is
# already there, and returns the copy made, if any. Called inside the transaction,
# so the copy is exactly the state the write starts from.
def first_copy(source: Path, directory: Path, identity: str) -> Path | None:
    target = directory / f"{source.name}.{identity.rsplit('/', 1)[-1]}{SUFFIX}"
    if target.exists():
        return None
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.partial")
    copy_in_child(source, partial)
    durable.publish(partial, target)
    return target
