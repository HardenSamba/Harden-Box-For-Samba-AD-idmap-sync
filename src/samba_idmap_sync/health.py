"""Whether the service is doing its job, read from its state (design 5.7)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict

from samba_idmap_sync.decide import FAST_RETRY, REFERENCE
from samba_idmap_sync.state import State


# True while a step's last failure is more recent than its last success.
def failing(state: State, name: str) -> bool:
    return state.marks.get(f"{name}_error", -1.0) > state.marks.get(f"{name}_ok", -1.0)


# The state as status prints it. The state keeps each step's last failure with its
# reason, also after a later success; status shows under "reasons" only the steps
# still failing, and the others under "resolved_reasons", so that an old failure
# does not read as the current one.
def report(state: State) -> str:
    data = asdict(state)
    data["reasons"] = {name: why for name, why in state.reasons.items()
                       if failing(state, name)}
    data["resolved_reasons"] = {name: why for name, why in state.reasons.items()
                                if not failing(state, name)}
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


# A time as an administrator reads it, in local time; 0 means the service never ran.
def when(moment: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment)) if moment else "never"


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
        return f"no pass has succeeded since {when(since)}" if late else None
    if now - success > 2 * state.interval_minutes * 60:
        return f"the last successful pass was at {when(success)}"
    return None


# The holder's problem, if any: a failed or overdue check, or a promotion that has
# not succeeded 10 minutes after the role change.
def holder_problem(state: State, now: float) -> str | None:
    if state.mode != REFERENCE or state.promoted_version != state.seen_version:
        late = now - (state.change_seen or state.started) > FAST_RETRY
        return "the promotion has not succeeded" if late else None
    checked = max(last(state, "check") or 0.0, last(state, "promote") or 0.0, state.started)
    if state.marks.get("check_error", -1.0) > checked:
        return f"the last check failed: {state.reasons.get('check', '')}"
    if now - checked > 2 * state.interval_minutes * 60:
        return f"no check has succeeded since {when(checked)}"
    return None


# Every problem that makes status fail. A role that cannot be read for three role
# checks is one in every mode.
def problems(state: State, now: float) -> list[str]:
    found: list[str] = []
    read = last(state, "role") or state.started
    if now - read > 3 * state.role_check_seconds:
        reason = state.reasons.get("role")
        found.append((f"the role has not been read since {when(read)}" if read
                      else "the role has never been read")
                     + (f": {reason}" if reason else ""))
    if state.holds is not None:
        problem = holder_problem(state, now) if state.holds else follower_problem(state, now)
        found += [problem] if problem else []
    return found
