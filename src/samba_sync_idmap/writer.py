"""Writing a plan into idmap.ldb, in one transaction."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.change import ADD, EVICT, Change
from samba_sync_idmap.idmapdb import CONFIG
from samba_sync_idmap.plan import Plan


# Adds a sidMap entry in the form Samba's own Python writes one. Going through
# the LDIF parser is what stores the SID in its binary form.
def add_entry(db: Any, change: Change) -> None:
    ldif = (f"dn: CN={change.sid}\nxidNumber: {change.new_xid}\nobjectSid: {change.sid}\n"
            f"objectClass: sidMap\ntype: {change.kind}\ncn: {change.sid}\n\n")
    db.add(next(db.parse_ldif(ldif))[1])


# Replaces attributes of one entry.
def replace(db: Any, dn: str, values: dict[str, str]) -> None:
    import ldb

    message = ldb.Message(ldb.Dn(db, dn))
    for name, value in values.items():
        message[name] = ldb.MessageElement(value, ldb.FLAG_MOD_REPLACE, name)
    db.modify(message)


# Writes one change.
def write_change(db: Any, change: Change) -> None:
    if change.action == EVICT:
        db.delete(f"CN={change.sid}")
    elif change.action == ADD:
        add_entry(db, change)
    else:
        replace(db, f"CN={change.sid}", {"xidNumber": str(change.new_xid), "type": change.kind})


# Writes the allocation state into CN=CONFIG.
def write_allocation(db: Any, target: Allocation) -> None:
    replace(db, CONFIG, {"lowerBound": str(target.bounds.low),
                         "upperBound": str(target.bounds.high),
                         "xidNumber": str(target.next_xid)})


# Writes the whole plan in one transaction: either every change lands or none does.
# before_write runs inside the transaction, before the first change.
def apply(db: Any, plan: Plan, before_write: Callable[[], object]) -> None:
    db.transaction_start()
    try:
        before_write()
        for change in plan.changes:
            write_change(db, change)
        if plan.allocation is not None:
            write_allocation(db, plan.allocation)
    except BaseException:
        db.transaction_cancel()
        raise
    db.transaction_commit()
