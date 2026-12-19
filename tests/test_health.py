"""The status command's rules (design 5.7)."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from samba_idmap_sync import cli, decide, health, state
from samba_idmap_sync.state import State

START = 1000.0


# A follower is healthy while its passes succeed, and not 10 minutes after a start
# with no successful pass, nor twice the interval after the last one.
def test_follower() -> None:
    state = State(started=START, holds=False, mode=decide.FOLLOWER,
                  marks={"role_ok": START + 590})
    assert health.problems(state, START + 590) == []
    assert health.problems(replace(state, marks={"role_ok": START + 610}), START + 610) == [
        f"no pass has succeeded since {health.when(START)}"]
    passed = replace(state, marks={"role_ok": START + 3700, "pull_ok": START + 10})
    assert health.problems(passed, START + 3700) == [
        f"the last successful pass was at {health.when(START + 10)}"]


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
        f"the role has not been read since {health.when(START)}: no sam"]


# Every threshold on both sides: the follower's twice the interval, the holder's
# check, the role's three periods and the promotion's 10 minutes. A warning never
# fails status.
def test_thresholds() -> None:
    follower = State(started=START, holds=False, mode=decide.FOLLOWER,
                     marks={"pull_ok": START + 10})
    at = START + 10 + 3600
    assert health.problems(replace(follower, marks={**follower.marks, "role_ok": at}), at) == []
    assert health.problems(replace(follower, marks={**follower.marks, "role_ok": at + 1}),
                           at + 1) != []
    holder = State(started=START, holds=True, mode=decide.REFERENCE, seen_version=1,
                   promoted_version=1, warning="promoted without the handover",
                   marks={"promote_ok": START})
    assert health.problems(replace(holder, marks={**holder.marks, "role_ok": START + 3600}),
                           START + 3600) == []
    assert health.problems(replace(holder, marks={**holder.marks, "role_ok": START + 3601}),
                           START + 3601) == [f"no check has succeeded since {health.when(START)}"]
    assert health.problems(State(started=START), START + 90) == []
    pending = State(started=START, holds=True, change_seen=START, marks={"role_ok": START + 600})
    assert health.problems(pending, START + 600) == []
    assert health.problems(replace(pending, marks={"role_ok": START + 601}), START + 601) == [
        "the promotion has not succeeded"]


# A holder promoted again ignores the checks of its earlier term.
def test_new_term_ignores_old_checks() -> None:
    state = State(started=START, holds=True, mode=decide.REFERENCE, seen_version=3,
                  promoted_version=3, reasons={"check": "old"},
                  marks={"check_ok": START, "check_error": START + 50,
                         "promote_ok": START + 90000, "role_ok": START + 90060})
    assert health.problems(state, START + 90060) == []


# A follower with a pass before the last role change but none since fails status
# 10 minutes after the change.
def test_pass_before_the_change_does_not_count() -> None:
    state = State(started=START, holds=False, mode=decide.FOLLOWER, change_seen=START + 100,
                  marks={"pull_ok": START + 50, "role_ok": START + 701})
    assert health.problems(state, START + 701) == [
        f"no pass has succeeded since {health.when(START + 100)}"]


# Times read as local dates; a service that never ran says so, with no empty reason.
def test_readable_times() -> None:
    assert health.when(0.0) == "never"
    assert health.problems(State(), 1000.0) == ["the role has never been read"]


# Status never shows a state it could not read as a fresh one: a missing,
# unreadable or damaged file exits 2 with its reason and prints no state.
def test_status_refuses_a_state_it_cannot_read(tmp_path: Path,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    status = ["--state-dir", str(tmp_path), "status"]
    assert cli.main(status) == 2
    assert "the service has not run" in capsys.readouterr().err
    (tmp_path / state.NAME).write_text("{", encoding="utf-8")
    assert cli.main(status) == 2
    assert capsys.readouterr().out == ""
    (tmp_path / state.NAME).write_text(state.dump(State(started=START)), encoding="utf-8")
    (tmp_path / state.NAME).chmod(0)
    if os.access(tmp_path / state.NAME, os.R_OK):
        pytest.skip("running as root, which reads any file")
    assert cli.main(status) == 2
    assert "permission denied; run status as root" in capsys.readouterr().err



# Status shows under reasons only the steps still failing: a failure followed by a
# success moves to resolved_reasons, as on a follower whose pull failed before its
# key was authorised and succeeded since.
def test_resolved_reasons_are_apart() -> None:
    denied = "cannot fetch the snapshot from dc1: Permission denied (publickey)."
    current = State(started=START, marks={"pull_error": START + 1, "pull_ok": START + 2,
                                        "role_error": START + 4, "role_ok": START + 3},
                  reasons={"pull": denied, "role": "no samba"})
    shown = json.loads(health.report(current))
    assert shown["reasons"] == {"role": "no samba"}
    assert shown["resolved_reasons"] == {"pull": denied}
    assert {key: shown[key] for key in shown if key != "resolved_reasons"} == {
        **json.loads(state.dump(current)), "reasons": {"role": "no samba"}}
