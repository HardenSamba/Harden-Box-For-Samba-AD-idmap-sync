"""What the service runs after each role check, decided without side effects (design 5.7)."""

from __future__ import annotations

from dataclasses import replace

from samba_idmap_sync.action import CHECK, DEMOTE, PROMOTE, PULL, Action
from samba_idmap_sync.observation import Observation
from samba_idmap_sync.state import State

HANDOVER_WINDOW = 120
FAST_RETRY = 600
FOLLOWER = "follower"
REFERENCE = "reference"


# The state after a successful role check. A new role version is a role change:
# its originator, when it is another controller, is the previous holder to take a
# handover from; otherwise, after a seizure, it is the last other holder seen.
def observed(state: State, obs: Observation, now: float) -> State:
    if state.identity != obs.identity:
        state = State(identity=obs.identity, started=state.started)
    changed = obs.version != state.seen_version
    origin = obs.originator if obs.originator not in (None, obs.self_host) else state.last_holder
    return replace(
        state, seen_version=obs.version, holder=obs.holder, holds=obs.holds,
        interval_minutes=obs.settings.interval_minutes,
        role_check_seconds=obs.settings.role_check_seconds,
        last_holder=state.last_holder if obs.holds else obs.holder,
        handover_from=(None if origin == obs.self_host else origin) if changed
        else state.handover_from,
        change_seen=now if changed else state.change_seen,
        pass_due=state.pass_due or changed or obs.holder != state.holder,
        marks={**state.marks, "role_ok": now})


# On the holder: check a promoted database every interval, or promote. The handover
# is asked for until the window after the role change closes, or until skipped.
def holder_action(state: State, obs: Observation, now: float, skip: bool) -> Action | None:
    if state.mode == REFERENCE and state.promoted_version == obs.version:
        return Action(CHECK) if now >= state.next_check else None
    late = skip or (state.change_seen is not None
                    and now - state.change_seen >= HANDOVER_WINDOW)
    source = () if state.handover_from is None or late else ("--from", state.handover_from)
    adopt = ("--adopt",) if state.mode is None and state.promoted_version is None else ()
    return Action(PROMOTE, source + adopt, obs.version)


# True when a follower's pass is due: on a role change or a new holder, every
# interval, and at every role check while passes fail soon after a change or a start.
def pass_due(state: State, now: float) -> bool:
    failing = state.marks.get("pull_error", -1.0) > state.marks.get("pull_ok", -1.0)
    recent = now - max(state.change_seen or 0.0, state.started) < FAST_RETRY
    return state.pass_due or now >= state.next_pass or (failing and recent)


# Records a role check and returns the state and the command to run next, if any.
def step(state: State, obs: Observation, now: float, skip: bool = False) -> tuple[
        State, Action | None]:
    state = observed(state, obs, now)
    if obs.holds:
        return state, holder_action(state, obs, now, skip)
    if state.mode != FOLLOWER:
        return state, Action(DEMOTE)
    return state, Action(PULL, ("--from", obs.holder)) if pass_due(state, now) else None
