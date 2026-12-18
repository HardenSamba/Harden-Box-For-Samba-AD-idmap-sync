"""The cache keys a committed pass still has to delete."""

from __future__ import annotations

from pathlib import Path

from samba_sync_idmap import durable, netcache

NAME = "pending-cache-keys"


# Records the keys before the pass commits, so that a pass interrupted after its
# commit still has its stale cache entries deleted by the next run.
def record(state_dir: Path, keys: list[str]) -> None:
    durable.write_text(state_dir / NAME, "".join(f"{key}\n" for key in keys))


# Deletes the recorded keys from Samba's cache, then forgets them. Returns how many
# keys were deleted.
def flush(state_dir: Path) -> int:
    path = state_dir / NAME
    if not path.exists():
        return 0
    deleted = netcache.invalidate(path.read_text(encoding="utf-8").split())
    path.unlink()
    return deleted
