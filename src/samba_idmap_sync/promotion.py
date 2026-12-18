"""What a controller writes when it becomes the PDC emulator holder."""

from __future__ import annotations

from samba_idmap_sync import planner
from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.change import EVICT, MODIFY, Change
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.mapping import Mapping
from samba_idmap_sync.plan import Plan
from samba_idmap_sync.snapshot import Snapshot
from samba_idmap_sync.xidrange import XidRange

GAP_AFTER_HANDOVER = 1000
GAP_WITHOUT_HANDOVER = 100000


# The local entries once the handover's changes are applied.
def merged(local: list[Mapping], changes: tuple[Change, ...]) -> list[Mapping]:
    by_sid = {item.sid: item for item in local}
    for change in changes:
        if change.action == EVICT:
            del by_sid[change.sid]
        else:
            by_sid[change.sid] = Mapping(change.sid, change.new_xid or 0, change.kind)
    return list(by_sid.values())


# The renumbering of every provisional entry, in allocation order, from start.
def renumbering(entries: list[Mapping], provisional: XidRange, start: int) -> list[Change]:
    moved = sorted((item for item in entries if provisional.contains(item.xid)),
                   key=lambda item: item.xid)
    return [Change(MODIFY, item.sid, item.kind, item.xid, start + offset)
            for offset, item in enumerate(moved)]


# The promotion: merge the handover, if any, renumber the provisional entries above
# a gap over the highest reference xid known, CN=CONFIG's own mark included, and
# make CN=CONFIG allocate after them. The gap is wider without a handover (5.2).
def build(handover: Snapshot | None, local: list[Mapping], current: Allocation,
          reference: XidRange, provisional: XidRange) -> Plan:
    pulled = () if handover is None else planner.differences(handover, local, provisional)
    entries = merged(local, pulled)
    marked = [current.next_xid - 1] if current.next_xid and reference.contains(
        current.next_xid - 1) and current.bounds == reference else []
    highest = max([item.xid for item in entries if reference.contains(item.xid)] + marked,
                  default=reference.low - 1)
    gap = GAP_WITHOUT_HANDOVER if handover is None else GAP_AFTER_HANDOVER
    start = highest + 1 + gap if highest >= reference.low else reference.low
    moved = renumbering(entries, provisional, start)
    following = start + len(moved)
    if following > reference.high:
        raise SyncError(f"promotion would go past the top of {reference.label()}")
    return Plan(pulled + tuple(moved), (), Allocation(reference, following))
