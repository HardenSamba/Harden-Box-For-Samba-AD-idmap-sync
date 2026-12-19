"""Recording the outcome of a command the service loop ran."""

from __future__ import annotations

from dataclasses import replace

from samba_idmap_sync.action import CHECK, DEMOTE, PULL, Action
from samba_idmap_sync.decide import FOLLOWER, HANDOVER_FAILED, REFERENCE
from samba_idmap_sync.state import State


# Why a promotion went ahead without its handover: the handover's own failure in
# this role change, or else the administrator's request.
def skip_reason(state: State) -> str:
    reason = state.reasons.get("promote", "")
    recent = state.marks.get("promote_error", -1.0) >= (state.change_seen or 0.0)
    return reason if recent and reason.startswith(HANDOVER_FAILED) else \
        "skipped by the administrator"


# The state once a promotion has succeeded. Skipping a handover that was due is
# kept as a warning; an adoption needs none.
def promoted(state: State, action: Action) -> State:
    skipped = state.handover_from is not None and "--from" not in action.args \
        and "--adopt" not in action.args
    warning = f"promoted without the handover from {state.handover_from}: " \
        f"{skip_reason(state)}" if skipped else None
    return replace(state, mode=REFERENCE, promoted_version=action.version, warning=warning,
                   check_due=False, adopt_due=False)


# The state once a command has ended: its success or failure, with the reason, is
# marked, and what it settled moves the mode and what is due.
def record(state: State, action: Action, ok: bool, reason: str, now: float) -> State:
    marks = {**state.marks, f"{action.name}_{'ok' if ok else 'error'}": now}
    reasons = state.reasons if ok else {**state.reasons, action.name: reason}
    state = replace(state, marks=marks, reasons=reasons)
    if action.name == CHECK:
        return replace(state, check_due=False)
    if action.name == PULL:
        return replace(state, pass_due=False)
    if not ok:
        return state
    if action.name == DEMOTE:
        return replace(state, mode=FOLLOWER, promoted_version=None, pass_due=True, warning=None)
    return promoted(state, action)
