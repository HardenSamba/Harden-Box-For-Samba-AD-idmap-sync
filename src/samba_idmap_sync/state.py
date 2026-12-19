"""The service's state, kept in a file so that it survives a restart (design 5.7)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from samba_idmap_sync import durable
from samba_idmap_sync.errors import SyncError

NAME = "state.json"


# What the service knows between role checks, tied to this controller's identity:
# the mode, role versions, holders and handover source that decide what runs, the
# last success, failure and reason of each step, where the reference comes from,
# and whether the next promotion keeps the database as it is (design 5.1, 5.7).
@dataclass(frozen=True)
class State:
    identity: str = ""
    mode: str | None = None
    seen_version: int | None = None
    promoted_version: int | None = None
    last_holder: str | None = None
    handover_from: str | None = None
    holder: str | None = None
    holds: bool | None = None
    interval_minutes: int = 30
    role_check_seconds: int = 30
    change_seen: float | None = None
    started: float = 0.0
    pass_due: bool = True
    check_due: bool = False
    config_problems: list[str] = field(default_factory=list)
    marks: dict[str, float] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    warning: str | None = None
    source: str | None = None
    adopt_due: bool = False
    handover_named: bool = False


# The state as written to the file.
def dump(state: State) -> str:
    return json.dumps(asdict(state), indent=2, sort_keys=True) + "\n"


# The state read from the file, or a fresh one when there is none or it cannot be read.
def load(state_dir: Path) -> State:
    path = state_dir / NAME
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return State(**data)
    except (OSError, ValueError, TypeError):
        return State()


# The state read from the file for status, which must not pass a state it cannot
# read for a fresh one: a missing file means the service never ran here, and an
# unreadable one is named with its reason, permission included.
def read(state_dir: Path) -> State:
    path = state_dir / NAME
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return State(**data)
    except FileNotFoundError:
        raise SyncError(f"no state in {path}: the service has not run on this "
                        "controller") from None
    except PermissionError:
        raise SyncError(f"cannot read {path}: permission denied; run status as "
                        "root") from None
    except (OSError, ValueError, TypeError) as failure:
        raise SyncError(f"cannot read {path}: {failure}") from None


# Writes the state so that a crash leaves either the old file or the new one.
def save(state_dir: Path, state: State) -> None:
    durable.write_text(state_dir / NAME, dump(state))
