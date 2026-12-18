"""The service loop's pieces: children, signals, the loop's turns and the relay."""

from __future__ import annotations

import json
import os
import signal
import socket
import sys
import threading
from pathlib import Path

import pytest

from conftest import IDENTITY, seen
from samba_idmap_sync import children, service, service_commands, signals, state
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
    assert action == Action(PROMOTE, ("--adopt",), 2) and reading is not None
    current = service.work(current, action, reading, [], tmp_path)
    assert ran == [["role"], ["promote", "--adopt"]] and not (tmp_path / service.SKIP).exists()
    assert state.load(tmp_path).promoted_version == 2
    assert service.summary(current).startswith("reference, holder dc1")


# A role that cannot be read is recorded with its reason, and nothing runs.
def test_unreadable_role(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(children, "run", lambda argv, limit: (False, "", "no sam.ldb"))
    current, action, reading = service.check_role(State(identity=IDENTITY), [], False)
    assert action is None and reading is None and current.reasons == {"role": "no sam.ldb"}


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
