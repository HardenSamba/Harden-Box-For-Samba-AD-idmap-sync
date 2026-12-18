"""Writing idmap.ldb when this controller gains or loses the PDC emulator role."""

from __future__ import annotations

from typing import Any

from samba_idmap_sync import allocation, idmapdb, passes, promotion
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.plan import Plan
from samba_idmap_sync.snapshot import Snapshot
from samba_idmap_sync.target import Target
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE


# True when the database is in the reference layout: CN=CONFIG allocates from the
# reference range and no provisional entry is left.
def reference_layout(db: Any) -> bool:
    return idmapdb.allocation(db).bounds == REFERENCE and not any(
        PROVISIONAL.contains(item.xid) for item in idmapdb.mappings(db))


# What a promotion writes. Any snapshot of the reference range is accepted as the
# handover, whatever its source.
def promotion_plan(db: Any, handover: Snapshot | None) -> Plan:
    if handover is not None and handover.reference != REFERENCE:
        raise SyncError(f"the handover's range {handover.reference.label()} is not the "
                        f"reference range {REFERENCE.label()}")
    return promotion.build(handover, idmapdb.mappings(db), REFERENCE, PROVISIONAL)


# Promotes this controller in one transaction (design 5.2). With adopt, a database
# already in the reference layout is left as it is: nothing was synchronised before.
def promote(db: Any, target: Target, handover: Snapshot | None, adopt: bool) -> Plan:
    return passes.commit(db, target, lambda: Plan((), (), None) if adopt and reference_layout(
        db) else promotion_plan(db, handover))


# What a demotion writes: CN=CONFIG moves to the provisional range, nothing else.
def demotion_plan(db: Any) -> Plan:
    current = idmapdb.allocation(db)
    wanted = allocation.target(current, PROVISIONAL, (item.xid for item in idmapdb.mappings(db)))
    return Plan((), (), None if wanted == current else wanted)


# Demotes this controller in one transaction, so it stops allocating reference xids.
def demote(db: Any, target: Target) -> Plan:
    return passes.commit(db, target, lambda: demotion_plan(db))
