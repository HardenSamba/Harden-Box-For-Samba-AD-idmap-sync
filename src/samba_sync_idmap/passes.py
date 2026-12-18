"""Export on the reference, and the plan and pass on every other controller."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from samba_sync_idmap import backup, cachekeys, idmapdb, netcache, planner, writer
from samba_sync_idmap.errors import SyncError
from samba_sync_idmap.plan import Plan
from samba_sync_idmap.snapshot import Snapshot
from samba_sync_idmap.xidrange import PROVISIONAL, REFERENCE


# The reference's snapshot. Refused while CN=CONFIG is not the reference range, or
# while provisional entries remain: both mean a role transfer is not finished.
def export(db: Any) -> Snapshot:
    current = idmapdb.allocation(db)
    if current.bounds != REFERENCE:
        raise SyncError(f"CN=CONFIG allocates from {current.bounds.label()}, not from the "
                        f"reference range {REFERENCE.label()}")
    local = idmapdb.mappings(db)
    leftover = [item for item in local if PROVISIONAL.contains(item.xid)]
    if leftover:
        raise SyncError(f"{len(leftover)} provisional entries remain, the first "
                        f"{leftover[0].sid}; they must be renumbered before an export")
    ordered = sorted((item for item in local if REFERENCE.contains(item.xid)),
                     key=lambda item: item.xid)
    return Snapshot(REFERENCE, tuple(ordered))


# What a pass would write here, refusing a snapshot of another reference range.
def plan_against(db: Any, snapshot: Snapshot) -> Plan:
    if snapshot.reference != REFERENCE:
        raise SyncError(f"the snapshot's range {snapshot.reference.label()} is not the "
                        f"reference range {REFERENCE.label()}")
    return planner.build(snapshot, idmapdb.mappings(db), idmapdb.allocation(db), PROVISIONAL)


# Writes the plan, keeping a first copy of the database, then deletes the cache
# entries the changes made stale.
def apply(db: Any, path: Path, plan: Plan, backup_dir: Path) -> None:
    writer.apply(db, plan, lambda: backup.first_copy(path, backup_dir))
    netcache.invalidate(cachekeys.keys(plan.changes))
