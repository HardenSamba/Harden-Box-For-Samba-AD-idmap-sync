"""The plan a pass computes from the reference snapshot and the local entries."""

from __future__ import annotations

from conftest import both, reference, sid
from samba_sync_idmap import planner
from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.change import ADD, EVICT, MODIFY, Change
from samba_sync_idmap.mapping import Mapping
from samba_sync_idmap.xidrange import PROVISIONAL, REFERENCE

SETTLED = Allocation(PROVISIONAL, 4000001)


# A controller that agrees with the reference and already allocates provisionally
# has nothing to write.
def test_agreement_is_empty() -> None:
    plan = planner.build(reference(both(1100, 3000001)), [both(1100, 3000001)], SETTLED,
                         PROVISIONAL)
    assert plan.is_empty()


# A SID the controller has never mapped is added; one mapped differently is modified.
def test_add_and_modify() -> None:
    plan = planner.build(reference(both(1100, 3000001), both(1101, 3000002)),
                         [both(1101, 3000009)], SETTLED, PROVISIONAL)
    assert plan.changes == (
        Change(ADD, sid(1100), "ID_TYPE_BOTH", None, 3000001),
        Change(MODIFY, sid(1101), "ID_TYPE_BOTH", 3000009, 3000002))


# A local entry holding an identifier the reference gives to another SID is evicted,
# before the writes that reuse its identifier.
def test_evicts_a_conflicting_entry() -> None:
    plan = planner.build(reference(both(1100, 3000001)), [both(1200, 3000001)], SETTLED,
                         PROVISIONAL)
    assert [change.action for change in plan.changes] == [EVICT, ADD]
    assert plan.changes[0].old_xid == 3000001


# Two SIDs that swapped identifiers are both modified, and neither is evicted.
def test_swap() -> None:
    plan = planner.build(reference(both(1100, 3000001), both(1101, 3000002)),
                         [both(1100, 3000002), both(1101, 3000001)], SETTLED, PROVISIONAL)
    assert [change.action for change in plan.changes] == [MODIFY, MODIFY]


# A change of kind alone is a modification.
def test_kind_change() -> None:
    local = Mapping(sid(1100), 3000001, "ID_TYPE_GID")
    plan = planner.build(reference(both(1100, 3000001)), [local], SETTLED, PROVISIONAL)
    assert plan.changes == (Change(MODIFY, sid(1100), "ID_TYPE_BOTH", 3000001, 3000001),)


# The fixed mappings written at provisioning lie outside both ranges and are kept,
# even when the reference maps the same SID inside its range.
def test_keeps_fixed_mappings() -> None:
    root = Mapping(sid(500), 0, "ID_TYPE_UID")
    nobody = Mapping("S-1-5-7", 65534, "ID_TYPE_UID")
    wanted = reference(Mapping(sid(500), 3000005, "ID_TYPE_BOTH"),
                       Mapping("S-1-5-7", 3000006, "ID_TYPE_BOTH"))
    plan = planner.build(wanted, [root, nobody], SETTLED, PROVISIONAL)
    assert plan.changes == () and plan.protected == (root, nobody)


# Any other entry outside both ranges is aligned like the rest: only the
# provisioning SIDs are protected.
def test_aligns_other_entries_outside_ranges() -> None:
    plan = planner.build(reference(both(1100, 3000040)), [both(1100, 5000003)], SETTLED,
                         PROVISIONAL)
    assert plan.changes == (Change(MODIFY, sid(1100), "ID_TYPE_BOTH", 5000003, 3000040),)


# Local entries the reference does not know are left alone when they conflict with nothing.
def test_leaves_unknown_entries() -> None:
    plan = planner.build(reference(both(1100, 3000001)),
                         [both(1100, 3000001), both(1300, 4000007), both(1301, 3000050)],
                         SETTLED, PROVISIONAL)
    assert plan.changes == ()


# A controller still allocating from the reference range is moved to the provisional
# range, past every provisional identifier it already uses.
def test_moves_allocation_to_provisional() -> None:
    plan = planner.build(reference(), [both(1300, 4000007)], Allocation(REFERENCE, 3000182),
                         PROVISIONAL)
    assert plan.allocation == Allocation(PROVISIONAL, 4000008)
