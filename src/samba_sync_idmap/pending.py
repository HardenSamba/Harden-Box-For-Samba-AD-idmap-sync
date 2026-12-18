"""The cache keys a committed pass still has to delete."""

from __future__ import annotations

from pathlib import Path

from samba_sync_idmap import durable, netcache
from samba_sync_idmap.errors import SyncError

NAME = "pending-cache-keys"


# Records the keys before the pass commits, so that a pass interrupted after its
# commit still has its stale cache entries deleted by the next run.
def record(state_dir: Path, keys: list[str]) -> None:
    durable.write_text(state_dir / NAME, "".join(f"{key}\n" for key in keys))


# Deletes the recorded keys from Samba's cache, then forgets them, and returns how
# many there were. Keys that could not be deleted stay recorded, and the run fails.
def flush(state_dir: Path, gencache: Path) -> int:
    path = state_dir / NAME
    if not path.exists():
        return 0
    if not netcache.available(gencache):
        raise SyncError(f"{netcache.NET} cannot write {gencache}; cache keys stay pending")
    keys = path.read_text(encoding="utf-8").split()
    failed = netcache.invalidate(keys)
    if failed:
        record(state_dir, failed)
        raise SyncError(f"{len(failed)} cache entries could not be deleted, the first "
                        f"{failed[0]}; they are kept for the next pass")
    path.unlink()
    return len(keys)
