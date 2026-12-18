"""The snapshot this controller serves to the others (design 5.5)."""

from __future__ import annotations

from typing import Any

from samba_idmap_sync import idmapdb
from samba_idmap_sync import snapshot as snapshots
from samba_idmap_sync.snapshot import Snapshot
from samba_idmap_sync.xidrange import REFERENCE


# Every reference-range entry, in identifier order. The source is reference only
# when the caller has established that this controller is a promoted holder.
def snapshot_of(db: Any, promoted: bool) -> Snapshot:
    ordered = sorted((item for item in idmapdb.mappings(db) if REFERENCE.contains(item.xid)),
                     key=lambda item: item.xid)
    return Snapshot(REFERENCE, tuple(ordered),
                    snapshots.REFERENCE if promoted else snapshots.HANDOVER)
