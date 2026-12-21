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
HANDOVER_FAILED = "handover from"
PDC_SOURCE = "pdc"


# True when a new role version only moved where the reference comes from: this
# controller was the reference at the last check and still is, through the PDC
# emulator role instead of the configuration file or the other way round. Its
# database is kept.
def kept(state: State, obs: Observation, changed: bool) -> bool:
    promoted = state.mode == REFERENCE and state.promoted_version == state.seen_version
    return changed and promoted and obs.holds and state.holds is True and \
        obs.holder == state.holder and (state.source or PDC_SOURCE) != obs.source


# The controller to take a handover from on a role change: the originator of the
# last change of fSMORoleOwner while the reference stays with the PDC emulator
# role, or else the last other reference seen; never this controller.
def previous(state: State, obs: Observation) -> str | None:
    origin = obs.originator if within_role(state, obs) else None
    return origin if origin not in (None, obs.self_host) else state.last_holder


# True when the reference comes from the PDC emulator role both before and after a
# change: no named reference is involved, so a previous holder answering as the
# reference has only not noticed the change yet.
def within_role(state: State, obs: Observation) -> bool:
    return obs.source == PDC_SOURCE and (state.source or PDC_SOURCE) == PDC_SOURCE


# The state after a successful role check. A new role version is a role change:
# its originator, when it is another controller, is the previous holder to take a
# handover from; otherwise, after a seizure, it is the last other holder seen. A
# change that only moved the reference's source is no handover but an adoption.
def observed(state: State, obs: Observation, now: float) -> State:
    if state.identity != obs.identity:
        state = State(identity=obs.identity, started=state.started)
    changed = obs.version != state.seen_version
    keep = kept(state, obs, changed)
    origin = None if keep else previous(state, obs)
    return replace(
        state, seen_version=obs.version, holder=obs.holder, holds=obs.holds,
        interval_minutes=obs.settings.interval_minutes,
        role_check_seconds=obs.settings.role_check_seconds,
        config_problems=list(obs.settings.problems),
        last_holder=state.last_holder if obs.holds else obs.holder,
        handover_from=(None if origin == obs.self_host else origin) if changed
        else state.handover_from,
        change_seen=now if changed else state.change_seen,
        pass_due=state.pass_due or changed or obs.holder != state.holder,
        source=obs.source, adopt_due=keep if changed else state.adopt_due,
        handover_named=not within_role(state, obs) if changed else state.handover_named,
        marks={**state.marks, "role_ok": now})


# True once the handover may be given up: the administrator skipped it, or it has
# itself failed since the role change and the window after the change has closed.
def handover_late(state: State, now: float, skip: bool) -> bool:
    since = state.change_seen or 0.0
    failed = state.marks.get("promote_error", -1.0) >= since and state.reasons.get(
        "promote", "").startswith(HANDOVER_FAILED)
    return skip or (failed and now - since >= HANDOVER_WINDOW)


# On the holder: check a promoted database every interval, or promote at this role
# version, with the handover until it may be given up.
def holder_action(state: State, obs: Observation, now: float, skip: bool) -> Action | None:
    if state.mode == REFERENCE and state.promoted_version == obs.version:
        last = max(state.marks.get("check_ok", 0.0), state.marks.get("check_error", 0.0),
                   state.marks.get("promote_ok", 0.0))
        due = state.check_due or now >= last + state.interval_minutes * 60
        return Action(CHECK) if due else None
    late = handover_late(state, now, skip)
    source: tuple[str, ...] = () if state.handover_from is None or late else (
        "--from", state.handover_from)
    if source and state.handover_named:
        source += ("--refuse-reference",)
    first = state.mode is None and state.promoted_version is None
    adopt = ("--adopt",) if first or state.adopt_due else ()
    return Action(PROMOTE, source + adopt + ("--version", str(obs.version)), obs.version)


# True when a follower's pass is due: on a role change or a new holder, an interval
# after the last attempt, and at every role check while passes fail soon after a
# change or a start.
def pass_due(state: State, now: float) -> bool:
    tried = max(state.marks.get("pull_ok", 0.0), state.marks.get("pull_error", 0.0))
    failing = state.marks.get("pull_error", -1.0) > state.marks.get("pull_ok", -1.0)
    recent = now - max(state.change_seen or 0.0, state.started) < FAST_RETRY
    return state.pass_due or now >= tried + state.interval_minutes * 60 or (failing and recent)


# Records a role check and returns the state and the command to run next, if any.
def step(state: State, obs: Observation, now: float, skip: bool = False) -> tuple[
        State, Action | None]:
    state = observed(state, obs, now)
    if obs.holds:
        return state, holder_action(state, obs, now, skip)
    if state.mode != FOLLOWER:
        return state, Action(DEMOTE)
    return state, Action(PULL, ("--from", obs.holder)) if pass_due(state, now) else None
