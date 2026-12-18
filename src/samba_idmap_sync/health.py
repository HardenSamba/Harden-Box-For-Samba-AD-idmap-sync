"""Whether the service is doing its job, read from its state (design 5.7)."""

from __future__ import annotations

from samba_idmap_sync.decide import FAST_RETRY, FOLLOWER, REFERENCE
from samba_idmap_sync.state import State


# The time a step last succeeded, or None.
def last(state: State, name: str) -> float | None:
    return state.marks.get(f"{name}_ok")


# The follower's problem, if any: no pass for twice the interval, or none since the
# service started or the role changed, 10 minutes after.
def follower_problem(state: State, now: float) -> str | None:
    since = max(state.change_seen or 0.0, state.started)
    success = last(state, "pull")
    if success is None or success < since:
        late = now - since > FAST_RETRY
        return f"no pass has succeeded since {since:.0f}" if late else None
    if now - success > 2 * state.interval_minutes * 60:
        return f"the last successful pass was at {success:.0f}"
    return None


# The holder's problem, if any: a failed or overdue check, or a promotion that has
# not succeeded 10 minutes after the role change.
def holder_problem(state: State, now: float) -> str | None:
    if state.mode != REFERENCE or state.promoted_version != state.seen_version:
        late = now - (state.change_seen or state.started) > FAST_RETRY
        return "the promotion has not succeeded" if late else None
    checked = last(state, "check") or last(state, "promote") or state.started
    if state.marks.get("check_error", -1.0) > checked:
        return f"the last check failed: {state.reasons.get('check', '')}"
    if now - checked > 2 * state.interval_minutes * 60:
        return f"no check has succeeded since {checked:.0f}"
    return None


# Every problem that makes status fail. A role that cannot be read for three role
# checks is one in every mode.
def problems(state: State, now: float) -> list[str]:
    found: list[str] = []
    read = last(state, "role") or state.started
    if now - read > 3 * state.role_check_seconds:
        found.append(f"the role has not been read since {read:.0f}: "
                     f"{state.reasons.get('role', '')}")
    if state.holds is not None and state.mode in (FOLLOWER, REFERENCE, None):
        problem = holder_problem(state, now) if state.holds else follower_problem(state, now)
        found += [problem] if problem else []
    return found
