"""A closed range of Unix identifiers, and the two ranges the module splits them into."""

from __future__ import annotations

from dataclasses import dataclass


# A closed range of Unix identifiers, both bounds included, as CN=CONFIG states them.
@dataclass(frozen=True)
class XidRange:
    low: int
    high: int

    # True when the identifier lies inside the range.
    def contains(self, xid: int) -> bool:
        return self.low <= xid <= self.high

    # The range written as low-high, for messages.
    def label(self) -> str:
        return f"{self.low}-{self.high}"


REFERENCE = XidRange(3000000, 4000000)
PROVISIONAL = XidRange(4000001, 5000000)
