"""The status command's rules and output (design 5.7)."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from samba_idmap_sync import cli, decide, health, state
from samba_idmap_sync.state import State

START = 1000.0
DENIED = "cannot fetch the snapshot from dc1: Permission denied (publickey)."


# The problems as status prints them.
def lines(current: State, now: float) -> list[str]:
    return [problem.line() for problem in health.problems(current, now)]


# A follower is healthy while its passes succeed, and not 10 minutes after a start
# with no successful pass, nor twice the interval after the last one.
def test_follower() -> None:
    current = State(started=START, holds=False, holder="dc1", mode=decide.FOLLOWER,
                    marks={"role_ok": START + 590})
    assert health.problems(current, START + 590) == []
    assert health.problems(replace(current, marks={"role_ok": START + 610}), START + 610) == [
        health.Problem("pull from dc1", "no pass has succeeded yet", START)]
    passed = replace(current, marks={"role_ok": START + 3700, "pull_ok": START + 10})
    assert health.problems(passed, START + 3700) == [
        health.Problem("pull from dc1", "no pass has run", START + 10)]
    denied = replace(passed, marks={**passed.marks, "pull_error": START + 3690},
                     reasons={"pull": DENIED})
    assert lines(denied, START + 3700) == [f"pull from dc1: {DENIED}"]


# The holder fails status when its check failed, and when its promotion has not
# succeeded 10 minutes after the change.
def test_holder() -> None:
    promoted = State(started=START, holds=True, mode=decide.REFERENCE, seen_version=2,
                     promoted_version=2, marks={"role_ok": START + 60, "promote_ok": START})
    assert health.problems(promoted, START + 60) == []
    failed = replace(promoted, marks={**promoted.marks, "check_error": START + 50},
                     reasons={"check": "provisional entries remain"})
    assert lines(failed, START + 60) == ["check: provisional entries remain"]
    pending = replace(promoted, mode=None, change_seen=START, marks={"role_ok": START + 700})
    assert lines(pending, START + 700) == ["promote: the promotion has not succeeded"]
    refused = replace(pending, marks={**pending.marks, "promote_error": START + 690},
                      reasons={"promote": "handover from dc3 failed"})
    assert lines(refused, START + 700) == ["promote: handover from dc3 failed"]


# A role that cannot be read for three role checks is a problem in every mode.
def test_role_unread() -> None:
    current = State(started=START, marks={"role_error": START + 100}, reasons={"role": "no sam"})
    assert health.problems(current, START + 80) == []
    assert health.problems(current, START + 100) == [health.Problem("role", "no sam", START)]
    stopped = State(started=START, marks={"role_ok": START + 10})
    assert lines(stopped, START + 101) == [
        f"role: not read for three role checks; {health.RUNNING}"]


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
                           START + 3601) == [health.Problem("check", "no check has run", START)]
    assert health.problems(State(started=START), START + 90) == []
    pending = State(started=START, holds=True, change_seen=START, marks={"role_ok": START + 600})
    assert health.problems(pending, START + 600) == []
    assert lines(replace(pending, marks={"role_ok": START + 601}), START + 601) == [
        "promote: the promotion has not succeeded"]


# A holder promoted again ignores the checks of its earlier term.
def test_new_term_ignores_old_checks() -> None:
    current = State(started=START, holds=True, mode=decide.REFERENCE, seen_version=3,
                    promoted_version=3, reasons={"check": "old"},
                    marks={"check_ok": START, "check_error": START + 50,
                           "promote_ok": START + 90000, "role_ok": START + 90060})
    assert health.problems(current, START + 90060) == []


# A follower with a pass before the last role change but none since fails status
# 10 minutes after the change.
def test_pass_before_the_change_does_not_count() -> None:
    current = State(started=START, holds=False, holder="dc1", mode=decide.FOLLOWER,
                    change_seen=START + 100, marks={"pull_ok": START + 50, "role_ok": START + 701})
    assert health.problems(current, START + 701) == [
        health.Problem("pull from dc1", "no pass has succeeded yet", START + 100)]


# Times read as local dates; a service that never ran says so.
def test_readable_times() -> None:
    assert health.when(0.0) == "never"
    assert lines(State(), 1000.0) == [f"role: never read; {health.RUNNING}"]


# A working synchronisation is one line; the configuration's problems and a
# promotion without handover follow as warnings, which do not fail status.
def test_report_when_it_works() -> None:
    follower = State(started=START, holds=False, holder="dc1", mode=decide.FOLLOWER,
                     marks={"role_ok": START + 60, "pull_ok": START + 30})
    assert health.report(follower, START + 60) == (
        0, f"OK: last pass at {health.when(START + 30)}, from dc1\n")
    holder = State(started=START, holds=True, mode=decide.REFERENCE, seen_version=1,
                   promoted_version=1, warning="promoted without the handover from dc3",
                   config_problems=["line 1: 'x' is not an option; it is ignored"],
                   marks={"role_ok": START + 60, "promote_ok": START + 5})
    assert health.report(holder, START + 60) == (0, (
        f"OK: this controller is the reference; last check at {health.when(START + 5)}\n"
        "warning: line 1: 'x' is not an option; it is ignored\n"
        "warning: promoted without the handover from dc3\n"))


# A starting synchronisation says what it waits for, with the last attempt's
# failure; it does not fail status.
def test_report_while_starting() -> None:
    follower = State(started=START, holds=False, holder="dc1", mode=decide.FOLLOWER)
    starting = replace(follower, marks={"role_ok": START + 60, "pull_error": START + 50},
                       reasons={"pull": DENIED})
    assert health.report(starting, START + 60) == (0, (
        f"WAITING: first pass from dc1 since {health.when(START)}\n"
        f"last attempt: {DENIED}\n"))
    code, text = health.report(State(started=START), START + 10)
    assert code == 0 and text.startswith("WAITING: the service started at ")
    promoting = State(started=START, holds=True, change_seen=START + 5,
                      marks={"role_ok": START + 60})
    assert health.report(promoting, START + 60) == (
        0, f"WAITING: promotion to reference since {health.when(START + 5)}\n")


# A failing synchronisation says since when, how many errors, and each one.
def test_report_when_it_fails() -> None:
    current = State(started=START, holds=False, holder="dc1", mode=decide.FOLLOWER,
                    marks={"pull_ok": START + 10, "pull_error": START + 3600,
                           "role_ok": START + 3600, "role_error": START + 3700},
                    reasons={"pull": DENIED, "role": "no sam"})
    assert health.report(current, START + 3700) == (1, (
        f"FAILING since {health.when(START + 10)}\nerrors: 2\n"
        "  role: no sam\n"
        f"  pull from dc1: {DENIED}\n"))
    assert health.report(State(), 1000.0) == (
        1, f"FAILING\nerrors: 1\n  role: never read; {health.RUNNING}\n")


# Status prints the report and exits with its code.
def test_status_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / state.NAME).write_text(state.dump(State()), encoding="utf-8")
    assert cli.main(["--state-dir", str(tmp_path), "status"]) == 1
    assert capsys.readouterr().out.startswith("FAILING\nerrors: 1\n")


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


# A controller that has not left the reference role reports its demote, not a
# pass, and never a pull failure of an earlier term.
def test_demote_is_the_step() -> None:
    current = State(started=START, holds=False, holder="dc1", mode=decide.REFERENCE,
                    marks={"role_ok": START + 700, "pull_error": START - 900,
                           "demote_error": START + 690},
                    reasons={"pull": DENIED, "demote": "idmap.ldb is locked"})
    assert lines(current, START + 700) == ["demote: idmap.ldb is locked"]
    assert health.report(current, START + 300) == (0, (
        f"WAITING: demote, then first pass from dc1, since {health.when(START)}\n"
        "last attempt: idmap.ldb is locked\n"))
    follower = replace(current, mode=decide.FOLLOWER,
                       marks={"role_ok": START + 700, "pull_error": START - 900})
    assert lines(follower, START + 700) == ["pull from dc1: no pass has succeeded yet"]
    assert health.report(follower, START + 300)[1] == (
        f"WAITING: first pass from dc1 since {health.when(START)}\n")


# The reference's OK line shows its last real check or promotion, not the start.
def test_reference_shows_its_last_check() -> None:
    holder = State(started=START + 300, holds=True, mode=decide.REFERENCE, seen_version=1,
                   promoted_version=1, marks={"role_ok": START + 360, "check_ok": START})
    assert health.report(holder, START + 360) == (
        0, f"OK: this controller is the reference; last check at {health.when(START)}\n")
