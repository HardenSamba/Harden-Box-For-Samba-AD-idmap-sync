"""Recording the outcome of a command the service loop ran."""

from __future__ import annotations

from dataclasses import replace

from samba_idmap_sync.action import CHECK, DEMOTE, PULL, Action
from samba_idmap_sync.decide import FOLLOWER, REFERENCE
from samba_idmap_sync.state import State


# The state once a promotion has succeeded. Skipping a handover that was due, after
# it failed or was waived, is kept as a warning.
def promoted(state: State, action: Action, now: float) -> State:
    skipped = state.handover_from is not None and "--from" not in action.args \
        and "--adopt" not in action.args
    reason = state.reasons.get("promote", "skipped by the administrator")
    warning = f"promoted without the handover from {state.handover_from}: {reason}" \
        if skipped else None
    return replace(state, mode=REFERENCE, promoted_version=action.version, warning=warning,
                   next_check=now + state.interval_minutes * 60)


# The state once a command has ended: its success or failure, with the reason, is
# marked, and what it settled moves the mode and the next due times.
def record(state: State, action: Action, ok: bool, reason: str, now: float) -> State:
    marks = {**state.marks, f"{action.name}_{'ok' if ok else 'error'}": now}
    reasons = state.reasons if ok else {**state.reasons, action.name: reason}
    state = replace(state, marks=marks, reasons=reasons)
    interval = state.interval_minutes * 60
    if action.name == CHECK:
        return replace(state, next_check=now + interval)
    if action.name == PULL:
        return replace(state, pass_due=False, next_pass=now + interval)
    if not ok:
        return state
    if action.name == DEMOTE:
        return replace(state, mode=FOLLOWER, promoted_version=None, pass_due=True, warning=None)
    return promoted(state, action, now)
