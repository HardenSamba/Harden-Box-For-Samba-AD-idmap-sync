"""What one pass will write."""

from __future__ import annotations

from dataclasses import dataclass

from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.change import Change
from samba_sync_idmap.mapping import Mapping


# The changes a pass writes, the local entries it refuses to touch, and the
# allocation state CN=CONFIG must end with, or None when it is already right.
@dataclass(frozen=True)
class Plan:
    changes: tuple[Change, ...]
    protected: tuple[Mapping, ...]
    allocation: Allocation | None

    # True when the pass has nothing to write.
    def is_empty(self) -> bool:
        return not self.changes and self.allocation is None

    # The lines verify prints and a pass writes to the journal.
    def describe(self) -> list[str]:
        lines = [change.describe() for change in self.changes]
        lines += [f"keep   {item.sid} {item.xid}: outside both ranges, never rewritten"
                  for item in self.protected]
        if self.allocation is not None:
            lines.append(f"config {self.allocation.bounds.label()}, "
                         f"next {self.allocation.next_xid}")
        return lines
