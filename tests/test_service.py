"""The service loop's pieces: children, signals, the loop's turns and the relay."""

from __future__ import annotations

import json
from dataclasses import replace
import os
import signal
import socket
import sys
import threading
from pathlib import Path

import pytest

from conftest import IDENTITY, seen
from samba_idmap_sync import children, sdnotify, service, service_commands, signals, state
from samba_idmap_sync.action import PROMOTE, Action
from samba_idmap_sync.state import State


# A child's exit status, output and last error line come back; one that runs past
# its limit is killed.
def test_children() -> None:
    script = "import sys; print('out'); print('samba-idmap-sync: refused', file=sys.stderr); " \
             "sys.exit(2)"
    assert children.run([sys.executable, "-c", script], 10) == (False, "out\n", "refused")
    assert children.run([sys.executable, "-c", "import time; time.sleep(30)"], 1) == (
        False, "", "killed after 1 s")


# SIGHUP ends the wait at once and says so; a plain timeout says it was not cut short.
def test_wait() -> None:
    reader = signals.install()
    try:
        assert not signals.wait(reader, 0.05)
        threading.Timer(0.1, os.kill, (os.getpid(), signal.SIGHUP)).start()
        assert signals.wait(reader, 10)
    finally:
        signal.set_wakeup_fd(-1)
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(number, signal.SIG_DFL)


# One turn of the loop on a holder: the role child's reading, then the promotion
# it calls for, recorded in the state file, with the skip request consumed.
def test_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []

    # Answers like the real children: the role as JSON, any other command succeeds.
    def child(argv: list[str], limit: int) -> tuple[bool, str, str]:
        ran.append(argv[argv.index("samba_idmap_sync") + 1:])
        return True, json.dumps(seen("dc1", 2, "dc2").as_dict()) if "role" in argv else "", ""

    monkeypatch.setattr(children, "run", child)
    (tmp_path / service.SKIP).touch()
    current, action, reading = service.check_role(State(started=1.0), [], True)
    assert reading is not None
    assert action == Action(PROMOTE, ("--adopt", "--version", "2"), 2)
    current = service.work(current, action, reading, [], tmp_path)
    assert ran == [["role"], ["promote", "--adopt", "--version", "2"]]
    assert not (tmp_path / service.SKIP).exists()
    assert state.load(tmp_path).promoted_version == 2
    assert service.summary(current).startswith("reference, holder dc1")


# A role that cannot be read is recorded with its reason, and nothing runs. The
# reason reaches the journal once, not at every role check, and again when it
# changes or comes back after a success.
def test_unreadable_role(monkeypatch: pytest.MonkeyPatch,
                         capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(children, "run", lambda argv, limit: (False, "", "no sam.ldb"))
    current, action, reading = service.check_role(State(identity=IDENTITY), [], False)
    assert action is None and reading is None and current.reasons == {"role": "no sam.ldb"}
    assert capsys.readouterr().out == "role: no sam.ldb\n"
    current, _, _ = service.check_role(current, [], False)
    assert capsys.readouterr().out == ""
    later = current.marks["role_error"] + 1
    recovered = replace(current, marks={**current.marks, "role_ok": later})
    service.check_role(recovered, [], False)
    assert capsys.readouterr().out == "role: no sam.ldb\n"
    restarted = replace(current, started=current.marks["role_error"] + 1)
    service.check_role(restarted, [], False)
    assert capsys.readouterr().out == "role: no sam.ldb\n"


# The relay copies what the serve socket answers to standard output.
def test_relay(tmp_path: Path, capsysbinary: pytest.CaptureFixture[bytes]) -> None:
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(tmp_path / "serve.sock"))
    server.listen(1)

    # Answers one connection, as a serve instance would.
    def answer() -> None:
        connection, _ = server.accept()
        connection.sendall(b'{"format": 1}\n')
        connection.close()

    threading.Thread(target=answer).start()
    args = type("Args", (), {"socket": tmp_path / "serve.sock"})()
    assert service_commands.relay(args) == 0  # type: ignore[arg-type]
    assert capsysbinary.readouterr().out == b'{"format": 1}\n'
    server.close()


# A full turn: the unit is ready after the role check, before any command runs; a
# skip request is dropped when no promotion is pending; SIGHUP makes a pass and a
# check due.
def test_full_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    reading = json.dumps(seen("dc2").as_dict())
    monkeypatch.setattr(children, "run", lambda argv, limit: events.append(
        argv[argv.index("samba_idmap_sync") + 1]) or (True, reading, ""))
    monkeypatch.setattr(sdnotify, "notify", lambda message: events.append(message[:7]))
    monkeypatch.setattr(signals, "wait", lambda reader, seconds: True)
    (tmp_path / service.SKIP).touch()
    current = service.turn(State(started=1.0), [], tmp_path, 0)
    assert events[:3] == ["role", "READY=1", "demote"]
    assert not (tmp_path / service.SKIP).exists()
    assert current.pass_due and current.check_due


# A bad configuration value is reported in the journal once, and kept in the state.
def test_settings_problems_are_reported(monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    reading = replace(seen("dc2"), settings=replace(seen("dc2").settings, problems=("bad",)))
    monkeypatch.setattr(children, "run",
                        lambda argv, limit: (True, json.dumps(reading.as_dict()), ""))
    current, _, _ = service.check_role(State(), [], False)
    assert "configuration: bad" in capsys.readouterr().out and current.config_problems == ["bad"]
    service.check_role(current, [], False)
    assert capsys.readouterr().out == ""


# A start makes a pass and a check due, whatever the state file says, so that a
# follower restarted between two passes does not wait a whole interval.
def test_start_makes_a_pass_due(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state.save(tmp_path, State(holds=False, mode="follower", pass_due=False, check_due=False))
    seen_first: list[State] = []

    # Records the state of the first turn, and stops the loop.
    def first_turn(current: State, options: list[str], state_dir: Path, wake: int) -> State:
        seen_first.append(current)
        raise children.Stopping()

    monkeypatch.setattr(service, "turn", first_turn)
    monkeypatch.setattr(signals, "install", lambda: 0)
    monkeypatch.setattr(sdnotify, "notify", lambda message: None)
    assert service.run([], tmp_path) == 0
    assert seen_first[0].pass_due and seen_first[0].check_due and seen_first[0].started > 0
