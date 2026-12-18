"""What a promotion writes, computed without a database."""

from __future__ import annotations

import pytest

from conftest import both, handover
from samba_idmap_sync import promotion
from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.change import ADD, MODIFY, Change
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE, XidRange

NONE = Allocation(PROVISIONAL, None)


# After a handover, provisional entries are renumbered 1000 above the highest
# reference xid known, locally or in the handover, and CN=CONFIG follows them.
def test_with_handover() -> None:
    local = [both(1100, 3000001), both(1200, 4000002), both(1201, 4000001)]
    plan = promotion.build(handover(both(1300, 3000050)), local, NONE, REFERENCE, PROVISIONAL)
    assert plan.changes == (
        Change(ADD, both(1300, 0).sid, "ID_TYPE_BOTH", None, 3000050),
        Change(MODIFY, both(1201, 0).sid, "ID_TYPE_BOTH", 4000001, 3001051),
        Change(MODIFY, both(1200, 0).sid, "ID_TYPE_BOTH", 4000002, 3001052))
    assert plan.allocation == Allocation(REFERENCE, 3001053)


# Without a handover the gap is 100000.
def test_without_handover() -> None:
    plan = promotion.build(None, [both(1100, 3000001)], NONE, REFERENCE, PROVISIONAL)
    assert plan.changes == () and plan.allocation == Allocation(REFERENCE, 3100002)


# A promotion that would go past the top of the reference range is refused.
def test_full_range() -> None:
    small = XidRange(3000000, 3000500)
    with pytest.raises(SyncError, match="past the top"):
        promotion.build(None, [both(1100, 3000001)], NONE, small, PROVISIONAL)


# A provisional entry the handover maps is moved to the handover's identifier, not
# renumbered; local reference entries count in the gap's base.
def test_merge_and_base() -> None:
    local = [both(1200, 4000001), both(1100, 3000900)]
    plan = promotion.build(handover(both(1200, 3000050)), local, NONE, REFERENCE, PROVISIONAL)
    assert plan.changes == (Change(MODIFY, both(1200, 0).sid, "ID_TYPE_BOTH", 4000001,
                                   3000050),)
    assert plan.allocation == Allocation(REFERENCE, 3001901)


# The top of the range: a promotion that fits exactly is accepted.
def test_exact_fit() -> None:
    fits = XidRange(3000000, 3100002)
    assert promotion.build(None, [both(1100, 3000001)], NONE, fits, PROVISIONAL).allocation == \
        Allocation(fits, 3100002)
    with pytest.raises(SyncError):
        promotion.build(None, [both(1100, 3000001)], NONE, XidRange(3000000, 3100001),
                        PROVISIONAL)


# CN=CONFIG's high-water mark counts in the gap's base: a promotion never lowers it.
def test_mark_counts() -> None:
    marked = Allocation(REFERENCE, 3100002)
    assert promotion.build(None, [both(1100, 3000001)], marked, REFERENCE,
                           PROVISIONAL).allocation == Allocation(REFERENCE, 3200002)
