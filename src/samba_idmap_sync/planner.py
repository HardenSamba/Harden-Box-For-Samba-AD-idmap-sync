"""Compares the reference snapshot with the local idmap.ldb."""

from __future__ import annotations

from samba_idmap_sync import allocation
from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.change import ADD, EVICT, MODIFY, Change
from samba_idmap_sync.mapping import Mapping
from samba_idmap_sync.plan import Plan
from samba_idmap_sync.snapshot import Snapshot
from samba_idmap_sync.xidrange import XidRange


# The change one reference mapping requires locally, or None when the entry agrees.
def change_for(wanted: Mapping, local: Mapping | None) -> Change | None:
    if local is None:
        return Change(ADD, wanted.sid, wanted.kind, None, wanted.xid)
    if local.xid == wanted.xid and local.kind == wanted.kind:
        return None
    return Change(MODIFY, wanted.sid, wanted.kind, local.xid, wanted.xid)


# True for a mapping provisioning writes to a local Unix account: nobody for
# S-1-5-7, root for the domain's -500, users for its -513. Those lie outside both
# ranges and are never rewritten or evicted; anything else is aligned.
def fixed(local: Mapping | None, ranges: tuple[XidRange, XidRange]) -> bool:
    if local is None or any(bounds.contains(local.xid) for bounds in ranges):
        return False
    return local.sid == "S-1-5-7" or (local.sid.startswith("S-1-5-21-")
                                      and local.sid.rsplit("-", 1)[1] in ("500", "513"))


# The local entries holding an identifier the reference gives to another SID.
# A fixed mapping lies outside the reference range, so it can never be one.
def evictions(snapshot: Snapshot, local: list[Mapping]) -> list[Change]:
    sids = {item.sid for item in snapshot.mappings}
    xids = {item.xid for item in snapshot.mappings}
    return [Change(EVICT, item.sid, item.kind, item.xid, None) for item in local
            if item.sid not in sids and item.xid in xids]


# The changes that make every SID of the snapshot map locally as in the snapshot,
# fixed provisioning mappings aside.
def differences(snapshot: Snapshot, local: list[Mapping], provisional: XidRange) -> tuple[
        Change, ...]:
    by_sid = {item.sid: item for item in local}
    ranges = (snapshot.reference, provisional)
    updates = [change_for(item, by_sid.get(item.sid)) for item in snapshot.mappings
               if not fixed(by_sid.get(item.sid), ranges)]
    return tuple(evictions(snapshot, local)) + tuple(c for c in updates if c is not None)


# What a pass must write so that every SID of the snapshot maps locally as on the
# reference, and so that this controller allocates in the provisional range.
def build(snapshot: Snapshot, local: list[Mapping], current: Allocation,
          provisional: XidRange) -> Plan:
    by_sid = {item.sid: item for item in local}
    ranges = (snapshot.reference, provisional)
    held = tuple(by_sid[item.sid] for item in snapshot.mappings
                 if fixed(by_sid.get(item.sid), ranges))
    wanted = allocation.target(current, provisional, (item.xid for item in local))
    return Plan(differences(snapshot, local, provisional), held,
                None if wanted == current else wanted)
