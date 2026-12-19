"""The service's decisions after each role check, and how outcomes move its state."""

from __future__ import annotations

from dataclasses import replace

from conftest import IDENTITY, seen
from samba_idmap_sync import decide, outcome, reference
from samba_idmap_sync.action import CHECK, DEMOTE, PROMOTE, PULL, Action
from samba_idmap_sync.state import State

START = 1000.0
FRESH = State(started=START)
LOST = "handover from dc2 failed: connection refused"


# Runs one role check and records the given outcome for the command it chose.
def turn(state: State, holder: str, now: float, ok: bool = True, version: int = 1,
         originator: str | None = None, why: str = "refused") -> tuple[State, Action | None]:
    state, action = decide.step(state, seen(holder, version, originator), now)
    if action is not None:
        state = outcome.record(state, action, ok, "" if ok else why, now)
    return state, action


# A promotion at the given version, with the given arguments before --version.
def promote(version: int, *args: str) -> Action:
    return Action(PROMOTE, (*args, "--version", str(version)), version)


# The first start ever on the holder adopts the database; the next role checks
# change nothing until a check is due, an interval after the promotion.
def test_first_start_on_the_holder_adopts() -> None:
    state, action = turn(FRESH, "dc1", START, originator="dc1")
    assert action == promote(1, "--adopt")
    assert state.mode == decide.REFERENCE and state.promoted_version == 1
    assert decide.step(state, seen("dc1"), START + 1799)[1] is None
    assert decide.step(state, seen("dc1"), START + 1800)[1] == Action(CHECK)


# A restart, which reloads the state file, never promotes again.
def test_restart_does_not_promote_again() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc1")
    restarted = replace(state, started=START + 500)
    assert decide.step(restarted, seen("dc1"), START + 501)[1] is None


# A transfer to this controller hands over from the controller that wrote the change.
def test_transfer_hands_over_from_the_originator() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, action = turn(state, "dc1", START + 30, version=2, originator="dc2")
    assert action == promote(2, "--from", "dc2")
    assert state.mode == decide.REFERENCE and state.warning is None


# A role that went away and came back between two checks is still a change.
def test_back_and_forth_between_checks_promotes_again() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc1")
    state, action = turn(state, "dc1", START + 30, version=3, originator="dc2")
    assert action == promote(3, "--from", "dc2")


# After a seizure, or when the originator cannot be found, the handover comes from
# the last other holder seen.
def test_seizure_hands_over_from_the_last_holder() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc2", START + 30)
    for originator in ("dc1", None):
        assert decide.step(state, seen("dc1", 2, originator), START + 60)[1] == promote(
            2, "--from", "dc2")


# A failing handover is retried for two minutes after the change, then given up with
# a warning that names its failure.
def test_handover_window() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, action = turn(state, "dc1", START + 30, False, 2, "dc2", LOST)
    assert action == promote(2, "--from", "dc2") and state.mode != decide.REFERENCE
    state, action = turn(state, "dc1", START + 149, False, 2, "dc2", LOST)
    assert action == promote(2, "--from", "dc2")
    state, action = turn(state, "dc1", START + 150, True, 2, "dc2")
    assert action == promote(2)
    assert state.warning == f"promoted without the handover from dc2: {LOST}"


# A promotion that failed for another reason keeps asking for the handover, however late.
def test_local_failure_keeps_the_handover() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc1", START + 30, False, 2, "dc2", "no space left on device")
    assert decide.step(state, seen("dc1", 2, "dc2"), START + 900)[1] == promote(
        2, "--from", "dc2")


# The administrator can skip the handover at once; the warning says so, not an
# older failure.
def test_skip() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state = replace(state, reasons={"promote": LOST}, marks={**state.marks,
                                                              "promote_error": START - 5})
    state, action = decide.step(state, seen("dc1", 2, "dc2"), START + 30, skip=True)
    assert action == promote(2)
    state = outcome.record(state, action, True, "", START + 30)
    assert state.warning == "promoted without the handover from dc2: skipped by the administrator"


# An adoption with a handover source records no warning.
def test_adoption_with_a_source_warns_nothing() -> None:
    state, action = turn(FRESH, "dc1", START, originator="dc2")
    assert action == promote(1, "--from", "dc2", "--adopt") and state.warning is None


# A holder that loses the role demotes, then pulls from the new holder at once. A
# failed demotion keeps the mode and is tried again at the next role check.
def test_demotion_then_pull() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc1")
    failed, action = turn(state, "dc2", START + 30, False, 2, "dc1")
    assert action == Action(DEMOTE) and failed.mode == decide.REFERENCE
    assert decide.step(failed, seen("dc2", 2, "dc1"), START + 60)[1] == Action(DEMOTE)
    state, _ = turn(failed, "dc2", START + 60, version=2, originator="dc1")
    assert state.mode == decide.FOLLOWER
    assert decide.step(state, seen("dc2", 2, "dc1"), START + 61)[1] == Action(
        PULL, ("--from", "dc2"))


# A follower pulls an interval after its last attempt, with the interval in force
# now; while passes fail soon after a change it retries at every role check.
def test_follower_pass_cadence() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, action = turn(state, "dc2", START + 1)
    assert action == Action(PULL, ("--from", "dc2"))
    assert turn(state, "dc2", START + 1800)[1] is None
    assert turn(state, "dc2", START + 1801)[1] == Action(PULL, ("--from", "dc2"))
    shorter = replace(seen("dc2"), settings=replace(seen("dc2").settings, interval_minutes=1))
    assert decide.step(state, shorter, START + 62)[1] == Action(PULL, ("--from", "dc2"))
    state, _ = turn(state, "dc2", START + 1900, ok=False, version=2)
    assert turn(state, "dc2", START + 1930, version=2)[1] is not None
    late, _ = turn(state, "dc2", START + 2600, ok=False, version=2)
    assert turn(late, "dc2", START + 2630, version=2)[1] is None


# After a restart, a failing pass is retried at every role check for 10 minutes
# from the start, even when the last role change is older.
def test_restart_retries_soon() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc2", START + 1, ok=False)
    restarted = replace(state, started=START + 5000)
    assert decide.step(restarted, seen("dc2"), START + 5030)[1] is not None


# A new holder, or a new role version with the same holder, makes a pass due at once.
def test_role_changes_make_a_pass_due() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc2", START + 1)
    assert turn(state, "dc3", START + 30)[1] == Action(PULL, ("--from", "dc3"))
    assert turn(state, "dc2", START + 30, version=2)[1] == Action(PULL, ("--from", "dc2"))


# A state file of another identity is set aside: the controller starts afresh.
def test_state_of_another_identity_is_ignored() -> None:
    old = State(identity="S-1-5-21-9/other", mode=decide.REFERENCE, promoted_version=1,
                seen_version=1, started=START)
    state, action = decide.step(old, seen("dc1", originator="dc1"), START)
    assert state.identity == IDENTITY and action == promote(1, "--adopt")


# A reference that stays the same controller when its source moves, from the PDC
# emulator role to smb.conf or back, keeps its database: an adoption, no handover.
def test_source_change_on_the_same_reference_adopts() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc1", START + 30, version=2, originator="dc2")
    named = reference.named_version("dc1")
    state, action = decide.step(state, seen("dc1", named, None, reference.SETTING), START + 60)
    assert action == promote(named, "--adopt")
    state = outcome.record(state, action, True, "", START + 60)
    assert not state.adopt_due and state.source == reference.SETTING
    assert decide.step(state, seen("dc1", 3, "dc1"), START + 90)[1] == promote(3, "--adopt")


# A named reference that moves to this controller hands over from the previous one,
# and a follower pulls from the named reference as soon as it is named.
def test_named_reference_moves() -> None:
    state, _ = turn(FRESH, "dc2", START)
    named = reference.named_version("dc1")
    state, action = decide.step(state, seen("dc1", named, None, reference.SETTING), START + 30)
    assert action == promote(named, "--from", "dc2", "--refuse-reference")
    follower, _ = turn(FRESH, "dc2", START)
    moved = reference.named_version("dc3")
    assert decide.step(follower, seen("dc3", moved, None, reference.SETTING), START + 30)[1] == \
        Action(PULL, ("--from", "dc3"))


# Back from a named reference to the PDC emulator holder, the handover comes from
# the named reference seen last, not from an old originator of the role.
def test_back_from_a_named_reference_hands_over_from_it() -> None:
    state, _ = turn(FRESH, "dc1", START, originator="dc2")
    named = reference.named_version("dc3")
    state, _ = turn(state, "dc3", START + 30, version=named, why="", ok=True)
    state = replace(state, source=reference.SETTING)
    _, action = decide.step(state, seen("dc1", 1, "dc2"), START + 60)
    assert action == promote(1, "--from", "dc3", "--refuse-reference")


# A source change while a promotion is still pending keeps its handover.
def test_source_change_during_a_pending_handover() -> None:
    state, _ = turn(FRESH, "dc2", START)
    state, _ = turn(state, "dc1", START + 30, ok=False, version=2, originator="dc2", why=LOST)
    named = reference.named_version("dc1")
    state, action = decide.step(state, seen("dc1", named, None, reference.SETTING), START + 60)
    assert action == promote(named, "--from", "dc2", "--refuse-reference")
    assert not state.adopt_due
