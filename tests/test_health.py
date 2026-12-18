"""The status command's rules (design 5.7)."""

from __future__ import annotations

from dataclasses import replace

from samba_idmap_sync import decide, health
from samba_idmap_sync.state import State

START = 1000.0


# A follower is healthy while its passes succeed, and not 10 minutes after a start
# with no successful pass, nor twice the interval after the last one.
def test_follower() -> None:
    state = State(started=START, holds=False, mode=decide.FOLLOWER,
                  marks={"role_ok": START + 590})
    assert health.problems(state, START + 590) == []
    assert health.problems(replace(state, marks={"role_ok": START + 610}), START + 610) == [
        f"no pass has succeeded since {START:.0f}"]
    passed = replace(state, marks={"role_ok": START + 3700, "pull_ok": START + 10})
    assert health.problems(passed, START + 3700) == [
        f"the last successful pass was at {START + 10:.0f}"]


# The holder fails status when its check failed, and when its promotion has not
# succeeded 10 minutes after the change.
def test_holder() -> None:
    promoted = State(started=START, holds=True, mode=decide.REFERENCE, seen_version=2,
                     promoted_version=2, marks={"role_ok": START + 60, "promote_ok": START})
    assert health.problems(promoted, START + 60) == []
    failed = replace(promoted, marks={**promoted.marks, "check_error": START + 50},
                     reasons={"check": "provisional entries remain"})
    assert health.problems(failed, START + 60) == [
        "the last check failed: provisional entries remain"]
    pending = replace(promoted, mode=None, change_seen=START, marks={"role_ok": START + 700})
    assert health.problems(pending, START + 700) == ["the promotion has not succeeded"]


# A role that cannot be read for three role checks is a problem in every mode.
def test_role_unread() -> None:
    state = State(started=START, marks={"role_error": START + 100}, reasons={"role": "no sam"})
    assert health.problems(state, START + 80) == []
    assert health.problems(state, START + 100) == [
        f"the role has not been read since {START:.0f}: no sam"]
