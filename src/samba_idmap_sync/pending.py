"""The cache keys a committed write still has to delete."""

from __future__ import annotations

from pathlib import Path

from samba_idmap_sync import durable, netcache
from samba_idmap_sync.errors import SyncError

NAME = "pending-cache-keys"
CHUNK = 200


# Records the keys before the write commits, so that a write interrupted after
# its commit still has its stale cache entries deleted by the next run.
def record(state_dir: Path, keys: list[str]) -> None:
    durable.write_text(state_dir / NAME, "".join(f"{key}\n" for key in keys))


# Deletes the recorded keys from Samba's cache, a chunk at a time, recording what
# is left after each chunk so that an interrupted flush still makes progress.
# Returns how many keys were deleted; keys that could not be deleted stay recorded.
def flush(state_dir: Path, gencache: Path) -> int:
    path = state_dir / NAME
    if not path.exists():
        return 0
    if not netcache.available(gencache):
        raise SyncError(f"{netcache.NET} cannot write {gencache}; cache keys stay pending")
    keys = path.read_text(encoding="utf-8").split()
    failed: list[str] = []
    for start in range(0, len(keys), CHUNK):
        failed += netcache.invalidate(keys[start:start + CHUNK])
        record(state_dir, failed + keys[start + CHUNK:])
    path.unlink()
    if failed:
        record(state_dir, failed)
        raise SyncError(f"{len(failed)} cache entries could not be deleted, the first "
                        f"{failed[0]}; they are kept for the next pass")
    return len(keys)
