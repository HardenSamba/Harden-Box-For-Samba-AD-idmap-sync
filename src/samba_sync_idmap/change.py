"""One write a pass makes to idmap.ldb."""

from __future__ import annotations

from dataclasses import dataclass

EVICT = "evict"
MODIFY = "modify"
ADD = "add"


# One write to idmap.ldb: the entry it concerns and its identifier before and after.
@dataclass(frozen=True)
class Change:
    action: str
    sid: str
    kind: str
    old_xid: int | None
    new_xid: int | None

    # One line for the journal and for verify.
    def describe(self) -> str:
        before = "-" if self.old_xid is None else str(self.old_xid)
        after = "-" if self.new_xid is None else str(self.new_xid)
        return f"{self.action:<7}{self.sid} {before} -> {after} {self.kind}"

    # The identifiers this change touches, before and after.
    def xids(self) -> tuple[int, ...]:
        return tuple(xid for xid in (self.old_xid, self.new_xid) if xid is not None)
