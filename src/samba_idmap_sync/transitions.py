"""Writing idmap.ldb when this controller gains or loses the PDC emulator role."""

from __future__ import annotations

from typing import Any

from samba_idmap_sync import allocation, durable, idmapdb, passes, promotion
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.plan import Plan
from samba_idmap_sync.snapshot import Snapshot
from samba_idmap_sync.target import Target
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE

PROMOTED = "promoted"


# True when the database is in the reference layout: CN=CONFIG allocates from the
# reference range and no provisional entry is left.
def reference_layout(db: Any) -> bool:
    return idmapdb.allocation(db).bounds == REFERENCE and not any(
        PROVISIONAL.contains(item.xid) for item in idmapdb.mappings(db))


# What a promotion writes. Any snapshot of the reference range is accepted as the
# handover, whatever its source. An adoption keeps the entries and only raises the
# high-water mark above what the handover shows was already given out.
def promotion_plan(db: Any, handover: Snapshot | None, adopt: bool) -> Plan:
    if handover is not None and handover.reference != REFERENCE:
        raise SyncError(f"the handover's range {handover.reference.label()} is not the "
                        f"reference range {REFERENCE.label()}")
    if not (adopt and reference_layout(db)):
        return promotion.build(handover, idmapdb.mappings(db), idmapdb.allocation(db),
                               REFERENCE, PROVISIONAL)
    current = idmapdb.allocation(db)
    given = [item.xid for item in (handover.mappings if handover else ())]
    if not given or max(given) < (current.next_xid or REFERENCE.low):
        return Plan((), (), None)
    return Plan((), (), allocation.Allocation(
        REFERENCE, max(given) + 1 + promotion.GAP_AFTER_HANDOVER))


# Promotes this controller in one transaction (design 5.2), once per role version:
# the version is recorded after the commit, and a promotion at a version already
# recorded, on a database in the reference layout, writes nothing.
def promote(db: Any, target: Target, handover: Snapshot | None, adopt: bool,
            version: int) -> Plan:
    record = target.state_dir / PROMOTED
    mark = f"{target.identity} {version}\n"
    if record.exists() and record.read_text(encoding="utf-8") == mark and reference_layout(db):
        return Plan((), (), None)
    return passes.commit(db, target, lambda: promotion_plan(db, handover, adopt),
                         lambda: durable.write_text(record, mark))


# What a demotion writes: CN=CONFIG moves to the provisional range, nothing else.
def demotion_plan(db: Any) -> Plan:
    current = idmapdb.allocation(db)
    wanted = allocation.target(current, PROVISIONAL, (item.xid for item in idmapdb.mappings(db)))
    return Plan((), (), None if wanted == current else wanted)


# Demotes this controller in one transaction, so it stops allocating reference xids.
def demote(db: Any, target: Target) -> Plan:
    return passes.commit(db, target, lambda: demotion_plan(db))
