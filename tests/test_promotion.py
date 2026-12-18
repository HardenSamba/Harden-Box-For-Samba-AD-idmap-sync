"""What a promotion writes, computed without a database."""

from __future__ import annotations

import pytest

from conftest import both, handover
from samba_idmap_sync import promotion
from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.change import ADD, MODIFY, Change
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE, XidRange


# After a handover, provisional entries are renumbered 1000 above the highest
# reference xid known, locally or in the handover, and CN=CONFIG follows them.
def test_with_handover() -> None:
    local = [both(1100, 3000001), both(1200, 4000002), both(1201, 4000001)]
    plan = promotion.build(handover(both(1300, 3000050)), local, REFERENCE, PROVISIONAL)
    assert plan.changes == (
        Change(ADD, both(1300, 0).sid, "ID_TYPE_BOTH", None, 3000050),
        Change(MODIFY, both(1201, 0).sid, "ID_TYPE_BOTH", 4000001, 3001051),
        Change(MODIFY, both(1200, 0).sid, "ID_TYPE_BOTH", 4000002, 3001052))
    assert plan.allocation == Allocation(REFERENCE, 3001053)


# Without a handover the gap is 100000.
def test_without_handover() -> None:
    plan = promotion.build(None, [both(1100, 3000001)], REFERENCE, PROVISIONAL)
    assert plan.changes == () and plan.allocation == Allocation(REFERENCE, 3100002)


# A promotion that would go past the top of the reference range is refused.
def test_full_range() -> None:
    small = XidRange(3000000, 3000500)
    with pytest.raises(SyncError, match="past the top"):
        promotion.build(None, [both(1100, 3000001)], small, PROVISIONAL)
