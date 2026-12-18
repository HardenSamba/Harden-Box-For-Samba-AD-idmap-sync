"""The allocation state a controller must hold."""

from __future__ import annotations

from samba_idmap_sync import allocation
from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE


# A controller that never allocated starts at the bottom of the range.
def test_starts_at_the_bottom() -> None:
    assert allocation.target(Allocation(PROVISIONAL, None), PROVISIONAL, []) == Allocation(
        PROVISIONAL, PROVISIONAL.low)


# A next identifier already ahead in the range is kept.
def test_keeps_a_next_identifier_ahead() -> None:
    current = Allocation(PROVISIONAL, 4000100)
    assert allocation.target(current, PROVISIONAL, [4000003]) == current


# Identifiers in use in the range push the next one past them; those of other ranges do not.
def test_skips_identifiers_in_use() -> None:
    target = allocation.target(Allocation(REFERENCE, 3000500), PROVISIONAL,
                               [3000600, 4000010, 4000002])
    assert target == Allocation(PROVISIONAL, 4000011)
