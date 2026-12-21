"""The command line: refusals, exit codes, and a full verify, apply, verify cycle."""

from __future__ import annotations

import io
import sys
from dataclasses import replace
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from conftest import IDENTITY, both, handover, reference, seen
from samba_idmap_sync import cli, decide, lock, netcache, passes, pending, role, snapshot, state
from samba_idmap_sync import transitions, transport
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.state import State
from test_idmapdb import database

pytest.importorskip("samba")


# A scratch smb.conf, the lock and state paths, and a non-PDC controller with net stubbed.
@pytest.fixture
def options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    (tmp_path / "smb.conf").write_text("[global]\n\tworkgroup = TEST\n", encoding="utf-8")
    monkeypatch.setenv("SMB_CONF_PATH", str(tmp_path / "smb.conf"))
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc2"))
    monkeypatch.setattr(netcache, "run", lambda command: 0)
    monkeypatch.setattr(netcache, "available", lambda gencache: True)
    return ["--idmap", str(tmp_path / "idmap.ldb"), "--state-dir", str(tmp_path / "state"),
            "--lock", str(tmp_path / "lock")]


# A snapshot file for the given reference.
def snapshot_file(tmp_path: Path) -> str:
    path = tmp_path / "snapshot.jsonl"
    path.write_text(snapshot.dump(reference(both(1100, 3000001))), encoding="utf-8")
    return str(path)


# verify exits 1 on a divergence and writes nothing; apply fixes it; verify then exits 0.
def test_cycle(tmp_path: Path, options: list[str]) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    before = (tmp_path / "idmap.ldb").read_bytes()
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 1
    assert (tmp_path / "idmap.ldb").read_bytes() == before
    assert cli.main([*options, "apply", "--snapshot", snapshot_file(tmp_path)]) == 0
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 0


# The snapshot can come from standard input.
def test_snapshot_from_stdin(tmp_path: Path, options: list[str],
                             monkeypatch: pytest.MonkeyPatch) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    monkeypatch.setattr("sys.stdin", io.StringIO(snapshot.dump(reference(both(1100, 3000002)))))
    assert cli.main([*options, "verify", "--snapshot", "-"]) == 1


# On the PDC emulator holder, verify and apply refuse with 2 and the database is untouched.
@pytest.mark.parametrize("command", ["verify", "apply"])
def test_refuses_on_the_reference(tmp_path: Path, options: list[str], command: str,
                                  monkeypatch: pytest.MonkeyPatch) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    before = (tmp_path / "idmap.ldb").read_bytes()
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc1"))
    assert cli.main([*options, command, "--snapshot", snapshot_file(tmp_path)]) == 2
    assert (tmp_path / "idmap.ldb").read_bytes() == before


# Errors exit 2, never 1: a missing database, which is not created, and a snapshot
# that is not text.
def test_errors_exit_2(tmp_path: Path, options: list[str]) -> None:
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 2
    assert not (tmp_path / "idmap.ldb").exists()
    database(tmp_path / "idmap.ldb", {})
    (tmp_path / "bad").write_bytes(b"\xff\xfe")
    assert cli.main([*options, "verify", "--snapshot", str(tmp_path / "bad")]) == 2


# serve answers a handover until the promotion at the current role version is
# recorded, then the reference snapshot.
def test_serve(tmp_path: Path, options: list[str], monkeypatch: pytest.MonkeyPatch,
               capsys: pytest.CaptureFixture[str]) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000001})
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc1", version=4))
    capsys.readouterr()
    assert cli.main([*options, "serve"]) == 0
    assert snapshot.parse(capsys.readouterr().out) == handover(both(1100, 3000001))
    state.save(tmp_path / "state", State(identity="S-1-5-21-9/other", promoted_version=4))
    assert cli.main([*options, "serve"]) == 0
    assert snapshot.parse(capsys.readouterr().out).source == snapshot.HANDOVER
    state.save(tmp_path / "state", State(identity=IDENTITY, promoted_version=4))
    assert cli.main([*options, "serve"]) == 0
    assert snapshot.parse(capsys.readouterr().out) == reference(both(1100, 3000001))
    monkeypatch.setattr(role, "observe", lambda lp, config: replace(seen("dc2", version=4)))
    assert cli.main([*options, "serve"]) == 0
    assert snapshot.parse(capsys.readouterr().out).source == snapshot.HANDOVER


# A promoted holder whose database holds a provisional entry serves only a handover.
def test_serve_needs_the_reference_layout(tmp_path: Path, options: list[str],
                                         monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000001, 1200: 4000001})
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc1", version=4))
    state.save(tmp_path / "state", State(identity=IDENTITY, promoted_version=4))
    capsys.readouterr()
    assert cli.main([*options, "serve"]) == 0
    assert snapshot.parse(capsys.readouterr().out).source == snapshot.HANDOVER


# A serving failure is written to standard output, where the puller reads it.
def test_serve_failure_reaches_the_puller(tmp_path: Path, options: list[str],
                                          capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([*options, "serve"]) == 2
    with pytest.raises(SyncError, match="could not serve: no idmap database"):
        snapshot.parse(capsys.readouterr().out)


# pull and sync fetch over SSH: pull from the host given, sync from the holder the
# directory names. A handover is refused: the holder has not promoted yet.
def test_pull_and_sync(tmp_path: Path, options: list[str],
                       monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    served = [handover(both(1100, 3000001)), reference(both(1100, 3000001))]
    monkeypatch.setattr(transport, "fetch", lambda host, port, directory: asked.append(
        host) or snapshot.dump(served.pop(0)))
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    assert cli.main([*options, "pull", "--from", "dc3"]) == 2
    assert cli.main([*options, "sync"]) == 0
    assert asked == ["dc3", "dc2"]
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 0


# promote refuses where the directory names another holder, and demote where it
# names this controller.
def test_transitions_follow_the_directory(tmp_path: Path, options: list[str],
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    assert cli.main([*options, "promote"]) == 2
    assert cli.main([*options, "demote"]) == 0
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc1"))
    assert cli.main([*options, "demote"]) == 2
    assert cli.main([*options, "check"]) == 2
    assert cli.main([*options, "promote", "--version", "7"]) == 2
    assert cli.main([*options, "promote", "--version", "1"]) == 0
    assert cli.main([*options, "check"]) == 0


# A handover that cannot be fetched fails the promotion with a reason the service
# recognises as a failed handover.
def test_failed_handover_is_named(tmp_path: Path, options: list[str],
                                  monkeypatch: pytest.MonkeyPatch,
                                  capsys: pytest.CaptureFixture[str]) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc1"))

    # Fails as an unreachable controller does.
    def unreachable(host: str, port: int, directory: Path) -> str:
        raise SyncError("connection refused")

    monkeypatch.setattr(transport, "fetch", unreachable)
    assert cli.main([*options, "promote", "--from", "dc2"]) == 2
    assert "handover from dc2 failed: connection refused" in capsys.readouterr().err


# When a named reference is involved, a previous holder that still serves a
# reference snapshot still takes itself for the reference: the promotion is refused
# with a reason the window never gives up. Within the PDC emulator role, the same
# snapshot is the handover of a holder that has not noticed the change yet.
def test_two_references_are_refused(tmp_path: Path, options: list[str],
                                    monkeypatch: pytest.MonkeyPatch,
                                    capsys: pytest.CaptureFixture[str]) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    monkeypatch.setattr(role, "observe", lambda lp, config: seen("dc1"))
    monkeypatch.setattr(transport, "fetch", lambda host, port, directory: snapshot.dump(
        reference(both(1100, 3000002))))
    assert cli.main([*options, "promote", "--from", "dc2", "--refuse-reference"]) == 2
    said = capsys.readouterr().err
    assert "dc2 still takes itself for the reference" in said
    assert decide.HANDOVER_FAILED not in said
    assert cli.main([*options, "promote", "--from", "dc2"]) == 0


# apply writes while holding the lock, and verify never takes it.
def test_apply_holds_the_lock(tmp_path: Path, options: list[str],
                              monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []

    # Records when the lock is taken and released.
    @contextmanager
    def recorded(path: Path) -> Iterator[None]:
        events.append("lock")
        yield
        events.append("unlock")

    monkeypatch.setattr(lock, "exclusive", recorded)
    monkeypatch.setattr(passes, "apply", lambda *args: events.append("apply") or (
        passes.plan_against(args[0], args[2])))
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 1
    assert cli.main([*options, "apply", "--snapshot", snapshot_file(tmp_path)]) == 0
    assert events == ["lock", "apply", "unlock"]


# Cache keys an interrupted pass left are deleted even when this run fails early.
def test_pending_keys_flushed_first(tmp_path: Path, options: list[str],
                                    monkeypatch: pytest.MonkeyPatch) -> None:
    deleted: list[str] = []
    monkeypatch.setattr(netcache, "run", lambda command: deleted.append(command[-1]) or 0)
    pending.record(tmp_path / "state", ["IDMAP/SID2XID/S-1-5-7"])
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cli.main([*options, "apply", "--snapshot", "-"]) == 2
    assert deleted == ["IDMAP/SID2XID/S-1-5-7"]
    assert not (tmp_path / "state" / pending.NAME).exists()


# A defect exits 2 with its traceback, and a missing Samba binding exits 2 too.
def test_unexpected_failures_exit_2(tmp_path: Path, options: list[str],
                                    monkeypatch: pytest.MonkeyPatch,
                                    capsys: pytest.CaptureFixture[str]) -> None:
    database(tmp_path / "idmap.ldb", {})
    monkeypatch.setattr(passes, "plan_against", lambda *args: {}["missing"])
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 2
    assert "KeyError" in capsys.readouterr().err
    monkeypatch.setitem(sys.modules, "samba.param", None)
    assert cli.main([*options, "verify", "--snapshot", snapshot_file(tmp_path)]) == 2


# A named reference's check fails when the Samba PDC emulator holder serves a
# reference snapshot too, and passes when that holder cannot be reached.
def test_check_finds_a_second_reference(tmp_path: Path, options: list[str],
                                        monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    database(tmp_path / "idmap.ldb", {1100: 3000002})
    named = replace(seen("dc1", 2**48, None, "setting"), pdc_holder="dc2")
    monkeypatch.setattr(role, "observe", lambda lp, config: named)
    monkeypatch.setattr(transitions, "reference_layout", lambda db: True)
    monkeypatch.setattr(transport, "fetch", lambda host, port, directory: snapshot.dump(
        reference(both(1100, 3000002))))
    assert cli.main([*options, "check"]) == 2
    assert "dc2 also takes itself for the reference" in capsys.readouterr().err

    # Fails as an unreachable controller does.
    def unreachable(host: str, port: int, directory: Path) -> str:
        raise SyncError("connection refused")

    monkeypatch.setattr(transport, "fetch", unreachable)
    assert cli.main([*options, "check"]) == 0
