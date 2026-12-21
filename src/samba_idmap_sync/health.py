"""Whether the synchronisation works, read from the service's state (design 5.7)."""

from __future__ import annotations

import time
from dataclasses import dataclass

from samba_idmap_sync.decide import FAST_RETRY, REFERENCE
from samba_idmap_sync.state import State

RUNNING = "is samba-idmap-sync.service running?"


# Something that keeps the synchronisation from working: the step, why it fails,
# and since when it has not worked (its last success, or the start or role change
# it should have followed).
@dataclass(frozen=True)
class Problem:
    step: str
    why: str
    since: float

    # The problem as status prints it.
    def line(self) -> str:
        return f"{self.step}: {self.why}"


# True while a step's last failure is more recent than its last success.
def failing(state: State, name: str) -> bool:
    return state.marks.get(f"{name}_error", -1.0) > state.marks.get(f"{name}_ok", -1.0)


# A step's last failure reason while it is failing, else the given text.
def cause(state: State, name: str, otherwise: str) -> str:
    return state.reasons.get(name, otherwise) if failing(state, name) else otherwise


# A time as an administrator reads it, in local time; 0 means the service never ran.
def when(moment: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment)) if moment else "never"


# The time a step last succeeded, or None.
def last(state: State, name: str) -> float | None:
    return state.marks.get(f"{name}_ok")


# Since when a follower should have had a successful pass: the service start or
# the last role change, whichever is later.
def follower_since(state: State) -> float:
    return max(state.change_seen or 0.0, state.started)


# The follower's problem, if any: no pass for twice the interval, or none since the
# service started or the role changed, 10 minutes after.
def follower_problem(state: State, now: float) -> Problem | None:
    since, success = follower_since(state), last(state, "pull")
    step = f"pull from {state.holder}"
    if success is None or success < since:
        late = now - since > FAST_RETRY
        return Problem(step, cause(state, "pull", "no pass has succeeded yet"), since) \
            if late else None
    if now - success > 2 * state.interval_minutes * 60:
        return Problem(step, cause(state, "pull", "no pass has run"), success)
    return None


# True once the holder's promotion at the role version it reads is recorded.
def promoted(state: State) -> bool:
    return state.mode == REFERENCE and state.promoted_version == state.seen_version


# The time of the holder's last successful check or promotion, or of the start.
def last_check(state: State) -> float:
    return max(last(state, "check") or 0.0, last(state, "promote") or 0.0, state.started)


# The holder's problem, if any: a failed or overdue check, or a promotion that has
# not succeeded 10 minutes after the role change.
def holder_problem(state: State, now: float) -> Problem | None:
    if not promoted(state):
        since = state.change_seen or state.started
        why = cause(state, "promote", "the promotion has not succeeded")
        return Problem("promote", why, since) if now - since > FAST_RETRY else None
    checked = last_check(state)
    if state.marks.get("check_error", -1.0) > checked:
        return Problem("check", state.reasons.get("check", "failed"), checked)
    if now - checked > 2 * state.interval_minutes * 60:
        return Problem("check", "no check has run", checked)
    return None


# Every problem that makes status fail. A role that cannot be read for three role
# checks is one in every mode.
def problems(state: State, now: float) -> list[Problem]:
    found: list[Problem] = []
    read = last(state, "role") or state.started
    if now - read > 3 * state.role_check_seconds:
        never = "never read" if not last(state, "role") else "not read for three role checks"
        found.append(Problem("role", cause(state, "role", f"{never}; {RUNNING}"), read))
    if state.holds is not None:
        problem = holder_problem(state, now) if state.holds else follower_problem(state, now)
        found += [problem] if problem else []
    return found


# The line of a synchronisation that has not failed: working, or still waiting for
# its first pass or its promotion, with the last attempt's failure if there is one.
def good(state: State) -> str:
    if state.holds is None:
        return f"WAITING: the service started at {when(state.started)}; " \
               "the role has not been read yet"
    if state.holds and promoted(state):
        return f"OK: this controller is the reference; last check at {when(last_check(state))}"
    if state.holds:
        since = when(state.change_seen or state.started)
        waiting = f"WAITING: promotion to reference since {since}"
        return waiting + (f"\nlast attempt: {state.reasons['promote']}"
                          if failing(state, "promote") and "promote" in state.reasons else "")
    success = last(state, "pull")
    if success is not None and success >= follower_since(state):
        return f"OK: last pass at {when(success)}, from {state.holder}"
    waiting = f"WAITING: first pass from {state.holder} since {when(follower_since(state))}"
    return waiting + (f"\nlast attempt: {state.reasons['pull']}"
                      if failing(state, "pull") and "pull" in state.reasons else "")


# What status prints, and its exit status: 0 when the synchronisation works or is
# still starting, 1 when it fails, with the number of errors and each one. The
# configuration's problems and a promotion without handover follow as warnings,
# which never fail status.
def report(state: State, now: float) -> tuple[int, str]:
    found = problems(state, now)
    if found:
        since = min(problem.since for problem in found)
        lines = [f"FAILING since {when(since)}" if since else "FAILING",
                 f"errors: {len(found)}", *(f"  {problem.line()}" for problem in found)]
    else:
        lines = [good(state)]
    warnings = [*state.config_problems, *([state.warning] if state.warning else [])]
    lines += [f"warning: {item}" for item in warnings]
    return (1 if found else 0), "\n".join(lines) + "\n"
