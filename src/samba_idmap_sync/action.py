"""One command the service loop runs in a child process."""

from __future__ import annotations

from dataclasses import dataclass

PROMOTE = "promote"
CHECK = "check"
DEMOTE = "demote"
PULL = "pull"


# The command's name, its arguments, and for a promotion the role version it is for.
@dataclass(frozen=True)
class Action:
    name: str
    args: tuple[str, ...] = ()
    version: int | None = None
