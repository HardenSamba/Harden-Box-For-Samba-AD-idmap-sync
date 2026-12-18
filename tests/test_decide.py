"""The service's decisions after each role check, and how outcomes move its state."""

from __future__ import annotations

from dataclasses import replace

from conftest import IDENTITY, seen
from samba_idmap_sync import decide, outcome
from samba_idmap_sync.action import CHECK, DEMOTE, PROMOTE, PULL, Action
from samba_idmap_sync.state import State

START = 1000.0
FRESH = State(started=START)


# Runs one role check and records the given outcome for the command it chose.
def turn(state: State, holder: str, now: float, ok: bool = True, version: int = 1,
         originator: str | None = None) -> tuple[State, Action | None]:
    state, action = decide.step(state, seen(holder, version, originator), now)
    if action is not None:
        state = outcome.record(state, action, ok, "" if ok else "refused", now)
    return state, action


# The first start ever on the holder adopts the database without a handover or a
# gap; the next role checks change nothing until a check is due.
def test_first_start_on_the_holder_adopts() -> None:
    state, action = turn(FRESH, "dc1", START, originator="dc1")
    assert action == Action(PROMOTE, ("--adopt",), 1)
    assert state.mode == decide.REFERENCE and state.promoted_version == 1
    assert decide.step(state, seen("dc1"), START + 30)[1] is None
    assert decide.step(state, seen("dc1"), START + 1801)[1] == Action(CHECK)


# A restart, which reloads the state file, never promotes again.
def test_restart_does_not_promote_again() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc1")
    restarted = replace(state, started=START + 500)
    assert decide.step(restarted, seen("dc1"), START + 501)[1] is None


# A transfer to this controller hands over from the controller that wrote the change.
def test_transfer_hands_over_from_the_originator() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, action = turn(state, "dc1", START + 30, version=2, originator="dc2")
    assert action == Action(PROMOTE, ("--from", "dc2"), 2)
    assert state.mode == decide.REFERENCE and state.warning is None


# A role that went away and came back between two checks is still a change.
def test_back_and_forth_between_checks_promotes_again() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc1")
    state, action = turn(state, "dc1", START + 30, version=3, originator="dc2")
    assert action == Action(PROMOTE, ("--from", "dc2"), 3)


# After a seizure the originator is this controller; the handover comes from the
# last other holder seen.
def test_seizure_hands_over_from_the_last_holder() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc2", START + 30)
    state, action = turn(state, "dc1", START + 60, version=2, originator="dc1")
    assert action == Action(PROMOTE, ("--from", "dc2"), 2)


# A failing handover is retried for two minutes, then skipped with a warning; an
# administrator can skip it at once.
def test_handover_window() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, action = turn(state, "dc1", START + 30, False, 2, "dc2")
    assert action is not None and action.args == ("--from", "dc2") and state.mode != "reference"
    state, action = turn(state, "dc1", START + 60, False, 2, "dc2")
    assert action is not None and action.args == ("--from", "dc2")
    assert decide.step(state, seen("dc1", 2, "dc2"), START + 60, skip=True)[1] == Action(
        PROMOTE, (), 2)
    state, action = turn(state, "dc1", START + 151, True, 2, "dc2")
    assert action == Action(PROMOTE, (), 2)
    assert state.warning == "promoted without the handover from dc2: refused"


# A holder that loses the role demotes, then pulls from the new holder at once.
def test_demotion_then_pull() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc1")
    state, action = turn(state, "dc2", START + 30, version=2, originator="dc1")
    assert action == Action(DEMOTE) and state.mode == decide.FOLLOWER
    state, action = decide.step(state, seen("dc2", 2, "dc1"), START + 31)
    assert action == Action(PULL, ("--from", "dc2"))


# A follower pulls every interval; while passes fail soon after a change it retries
# at every role check, and later only every interval.
def test_follower_pass_cadence() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, action = turn(state, "dc2", START + 1)
    assert action == Action(PULL, ("--from", "dc2"))
    assert turn(state, "dc2", START + 60)[1] is None
    assert turn(state, "dc2", START + 1802)[1] == Action(PULL, ("--from", "dc2"))
    state, _ = turn(state, "dc2", START + 1900, ok=False, version=2)
    assert turn(state, "dc2", START + 1930, version=2)[1] is not None
    late, _ = turn(state, "dc2", START + 2600, ok=False, version=2)
    assert turn(late, "dc2", START + 2630, version=2)[1] is None


# A new holder makes a pass due at once, even without a role-version change.
def test_new_holder_makes_a_pass_due() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc2", START + 1)
    assert turn(state, "dc3", START + 30)[1] == Action(PULL, ("--from", "dc3"))


# A state file of another identity is set aside: the controller starts afresh.
def test_state_of_another_identity_is_ignored() -> None:
    old = State(identity="S-1-5-21-9/other", mode=decide.REFERENCE, promoted_version=1,
                seen_version=1, started=START)
    state, action = decide.step(old, seen("dc1", originator="dc1"), START)
    assert state.identity == IDENTITY and action == Action(PROMOTE, ("--adopt",), 1)
