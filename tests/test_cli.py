"""The command line: refusals, exit codes, and a full verify, apply, verify cycle."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from conftest import both, reference
from samba_sync_idmap import cli, netcache, role, snapshot
from test_idmapdb import database

pytest.importorskip("samba")


# A scratch smb.conf, the lock and state paths, and a non-PDC controller with net stubbed.
@pytest.fixture
def options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    (tmp_path / "smb.conf").write_text("[global]\n\tworkgroup = TEST\n", encoding="utf-8")
    monkeypatch.setenv("SMB_CONF_PATH", str(tmp_path / "smb.conf"))
    monkeypatch.setattr(role, "holds_pdc", lambda lp: False)
    monkeypatch.setattr(netcache, "run", lambda command: 0)
    monkeypatch.setattr(netcache, "available", lambda: True)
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
    monkeypatch.setattr(role, "holds_pdc", lambda lp: True)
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
