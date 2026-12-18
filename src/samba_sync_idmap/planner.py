"""Compares the reference snapshot with the local idmap.ldb."""

from __future__ import annotations

from samba_sync_idmap import allocation
from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.change import ADD, EVICT, MODIFY, Change
from samba_sync_idmap.mapping import Mapping
from samba_sync_idmap.plan import Plan
from samba_sync_idmap.snapshot import Snapshot
from samba_sync_idmap.xidrange import XidRange


# The change one reference mapping requires locally, or None when the entry agrees.
def change_for(wanted: Mapping, local: Mapping | None) -> Change | None:
    if local is None:
        return Change(ADD, wanted.sid, wanted.kind, None, wanted.xid)
    if local.xid == wanted.xid and local.kind == wanted.kind:
        return None
    return Change(MODIFY, wanted.sid, wanted.kind, local.xid, wanted.xid)


# True for a local entry outside both ranges, as the fixed mappings written at
# provisioning are: those point at local Unix accounts and are never rewritten.
def protected(local: Mapping | None, ranges: tuple[XidRange, XidRange]) -> bool:
    return local is not None and not any(bounds.contains(local.xid) for bounds in ranges)


# The local entries holding an identifier the reference gives to another SID.
def evictions(snapshot: Snapshot, local: list[Mapping]) -> list[Change]:
    sids = {item.sid for item in snapshot.mappings}
    xids = {item.xid for item in snapshot.mappings}
    return [Change(EVICT, item.sid, item.kind, item.xid, None) for item in local
            if item.sid not in sids and item.xid in xids]


# What a pass must write so that every SID of the snapshot maps locally as on the
# reference, and so that this controller allocates in the provisional range.
def build(snapshot: Snapshot, local: list[Mapping], current: Allocation,
          provisional: XidRange) -> Plan:
    by_sid = {item.sid: item for item in local}
    ranges = (snapshot.reference, provisional)
    held = tuple(by_sid[item.sid] for item in snapshot.mappings
                 if protected(by_sid.get(item.sid), ranges))
    skipped = {item.sid for item in held}
    updates = [change_for(item, by_sid.get(item.sid)) for item in snapshot.mappings
               if item.sid not in skipped]
    changes = tuple(evictions(snapshot, local)) + tuple(c for c in updates if c is not None)
    wanted = allocation.target(current, provisional, (item.xid for item in local))
    return Plan(changes, held, None if wanted == current else wanted)
