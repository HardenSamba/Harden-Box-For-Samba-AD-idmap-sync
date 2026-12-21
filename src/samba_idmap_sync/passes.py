"""A pass on a follower, and the transaction every write to idmap.ldb goes through."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from samba_idmap_sync import backup, cachekeys, idmapdb, netcache, pending, planner
from samba_idmap_sync import snapshot as snapshots
from samba_idmap_sync import transaction, writer
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.plan import Plan
from samba_idmap_sync.settings import CONFIG
from samba_idmap_sync.snapshot import Snapshot
from samba_idmap_sync.target import Target
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE


# What a pass would write here. A pass follows only a promoted holder, so a
# handover snapshot is refused, as is a snapshot of another reference range.
def plan_against(db: Any, snapshot: Snapshot) -> Plan:
    if snapshot.reference != REFERENCE:
        raise SyncError(f"the snapshot's range {snapshot.reference.label()} is not the "
                        f"reference range {REFERENCE.label()}")
    if snapshot.source != snapshots.REFERENCE:
        raise SyncError("the holder has not finished its promotion, or does not take itself "
                        "for the reference (check reference and reference priority in "
                        f"{CONFIG.name} on every controller); it serves only a handover")
    return planner.build(snapshot, idmapdb.mappings(db), idmapdb.allocation(db), PROVISIONAL)


# Writes a plan, inside the caller's transaction: takes the first backup, writes the
# changes and records their cache keys. Refused when stale cache entries could not
# be deleted afterwards.
def write(db: Any, target: Target, plan: Plan) -> Plan:
    if plan.is_empty():
        return plan
    if not netcache.available(target.gencache):
        raise SyncError(f"{netcache.NET} cannot run or cannot write {target.gencache}, so "
                        "stale cache entries would stay")
    backup.first_copy(target.idmap, target.state_dir, target.identity)
    writer.write_plan(db, plan)
    pending.record(target.state_dir, cachekeys.keys(plan.changes))
    return plan


# Plans and writes in one transaction: the state is read inside it, so no
# allocation by Samba can slip in between. Then journals every change, runs what
# must follow the commit, and deletes the cache entries made stale.
def commit(db: Any, target: Target, planning: Callable[[], Plan],
           committed: Callable[[], None] = lambda: None) -> Plan:
    plan = transaction.run(db, lambda: write(db, target, planning()))
    print("\n".join(plan.describe()) or "nothing to change", flush=True)
    committed()
    pending.flush(target.state_dir, target.gencache)
    return plan


# One pass against a promoted holder's snapshot. The caller first deletes the
# cache keys an interrupted pass left.
def apply(db: Any, target: Target, snapshot: Snapshot) -> Plan:
    return commit(db, target, lambda: plan_against(db, snapshot))
