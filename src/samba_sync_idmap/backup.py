"""The copy of idmap.ldb kept before the module first writes it."""

from __future__ import annotations

import shutil
from pathlib import Path

SUFFIX = ".before-samba-sync-idmap"


# Copies the database into the directory unless a copy is already there, and
# returns the copy made, if any. Called inside the pass's transaction, which keeps
# every other writer out, so the copy is consistent.
def first_copy(source: Path, directory: Path) -> Path | None:
    target = directory / f"{source.name}{SUFFIX}"
    if target.exists():
        return None
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target
