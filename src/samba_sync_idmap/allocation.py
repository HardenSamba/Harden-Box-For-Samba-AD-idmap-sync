"""The allocation state CN=CONFIG holds, and the one a controller must hold."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from samba_sync_idmap.xidrange import XidRange


# The range Samba allocates new identifiers from, and the next one it will hand out.
# The next identifier is None until Samba has allocated once.
@dataclass(frozen=True)
class Allocation:
    bounds: XidRange
    next_xid: int | None


# The state that makes Samba allocate in the wanted range without handing out an
# identifier already in use there; the current next identifier is kept when it is ahead.
def target(current: Allocation, wanted: XidRange, used: Iterable[int]) -> Allocation:
    floor = max((xid for xid in used if wanted.contains(xid)), default=wanted.low - 1) + 1
    ahead = current.next_xid is not None and wanted.contains(current.next_xid)
    start = current.next_xid if ahead and current.next_xid is not None else wanted.low
    return Allocation(wanted, max(floor, start))
