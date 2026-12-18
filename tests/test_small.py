"""Cache keys and their deletion, the backup copy, durable files, the lock, DNs."""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import sid
from samba_idmap_sync import backup, cachekeys, durable, lock, netcache, pending, role
from samba_idmap_sync.change import EVICT, MODIFY, Change
from samba_idmap_sync.errors import SyncError

SRC = str(Path(__file__).resolve().parents[1] / "src")
GENCACHE = Path("/nonexistent/gencache.tdb")
HOLD = ("import sys, time\nfrom pathlib import Path\nfrom samba_idmap_sync import lock\n"
        "with lock.exclusive(Path(sys.argv[1])):\n    print('held', flush=True)\n"
        "    time.sleep(60)\n")


# Every key that may hold a stale answer is deleted, each once, the new identifier's too.
def test_cache_keys() -> None:
    changes = [Change(MODIFY, sid(1100), "ID_TYPE_BOTH", 3000182, 4000001),
               Change(EVICT, sid(1200), "ID_TYPE_BOTH", 4000001, None)]
    assert cachekeys.keys(changes) == [
        f"IDMAP/SID2XID/{sid(1100)}", "IDMAP/UID2SID/3000182", "IDMAP/GID2SID/3000182",
        "IDMAP/UID2SID/4000001", "IDMAP/GID2SID/4000001", f"IDMAP/SID2XID/{sid(1200)}"]


# Each key is deleted with net cache del. When net fails, the key counts as
# deleted only if net cache get no longer finds it.
def test_invalidate_runs_net_per_key() -> None:
    seen: list[list[str]] = []
    answers = {("del", "A"): 0, ("del", "B"): 255, ("get", "B"): 255,
               ("del", "C"): 255, ("get", "C"): 0}

    # Answers as net would: B was not cached, C could not be deleted.
    def net(command: list[str]) -> int:
        seen.append(command)
        return answers[(command[2], command[3])]

    assert netcache.invalidate(["A", "B", "C"], net) == ["C"]
    assert [command[2:] for command in seen] == [
        ["del", "A"], ["del", "B"], ["get", "B"], ["del", "C"], ["get", "C"]]


# The first copy is made once and never overwritten.
def test_backup_is_made_once(tmp_path: Path) -> None:
    source = tmp_path / "idmap.ldb"
    source.write_bytes(b"first")
    made = backup.first_copy(source, tmp_path / "state", "domain/guid")
    source.write_bytes(b"second")
    assert made is not None and made.name == f"idmap.ldb.guid{backup.SUFFIX}"
    assert backup.first_copy(source, tmp_path / "state", "domain/guid") is None
    assert backup.first_copy(source, tmp_path / "state", "domain/other") is not None
    assert made.read_bytes() == b"first"


# A copy that failed leaves no file under the backup's name, so the next pass tries again.
def test_failed_backup_is_not_kept(tmp_path: Path) -> None:
    with pytest.raises(SyncError, match="cannot copy"):
        backup.first_copy(tmp_path / "missing.ldb", tmp_path / "state", "domain/guid")
    assert not list((tmp_path / "state").iterdir())


# Recorded keys survive until a flush deletes them from the cache, once.
def test_pending_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(netcache, "run", lambda command: seen.append(command) or 0)
    monkeypatch.setattr(netcache, "available", lambda gencache: True)
    pending.record(tmp_path, ["IDMAP/SID2XID/S-1-5-7", "IDMAP/UID2SID/1"])
    assert pending.flush(tmp_path, GENCACHE) == 2 and pending.flush(tmp_path, GENCACHE) == 0
    assert [command[-1] for command in seen] == ["IDMAP/SID2XID/S-1-5-7", "IDMAP/UID2SID/1"]


# A key net could not delete stays recorded, and the flush fails loudly.
def test_pending_keys_kept_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(netcache, "run", lambda command: 0 if command[3] == "A" else 255
                        if command[2] == "del" else 0)
    monkeypatch.setattr(netcache, "available", lambda gencache: True)
    pending.record(tmp_path, ["A", "B"])
    with pytest.raises(SyncError, match="could not be deleted, the first B"):
        pending.flush(tmp_path, GENCACHE)
    assert (tmp_path / pending.NAME).read_text() == "B\n"


# When net cannot write the cache, nothing is tried and every key stays recorded:
# net would report each one as already gone.
def test_pending_keys_kept_without_cache_access(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(netcache, "run", lambda command: pytest.fail("net was run"))
    monkeypatch.setattr(netcache, "available", lambda gencache: False)
    pending.record(tmp_path, ["A"])
    with pytest.raises(SyncError, match="cache keys stay pending"):
        pending.flush(tmp_path, GENCACHE)
    assert (tmp_path / pending.NAME).read_text() == "A\n"


# net counts as usable only when it can be run and the cache, if any, is writable.
def test_available(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(netcache, "NET", sys.executable)
    assert netcache.available(tmp_path / "absent.tdb")
    monkeypatch.setattr(netcache, "NET", str(tmp_path / "net"))
    assert not netcache.available(tmp_path / "absent.tdb")


# A file published durably replaces the final name whole.
def test_publish(tmp_path: Path) -> None:
    durable.write_text(tmp_path / "state" / "file", "text\n")
    assert (tmp_path / "state" / "file").read_text() == "text\n"
    assert list((tmp_path / "state").iterdir()) == [tmp_path / "state" / "file"]


# A second process waits while the lock is held, so two passes never write at once.
def test_lock_excludes_another_process(tmp_path: Path) -> None:
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(tmp_path / "lock")], stdout=subprocess.PIPE,
        env={**os.environ, "PYTHONPATH": SRC})
    assert holder.stdout is not None and holder.stdout.readline() == b"held\n"
    with open(tmp_path / "lock", "a", encoding="utf-8") as handle:
        with pytest.raises(BlockingIOError):
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    holder.kill()
    holder.wait()


# The lock can be taken again once released.
def test_lock_is_released(tmp_path: Path) -> None:
    for _ in range(2):
        with lock.exclusive(tmp_path / "lock"):
            assert (tmp_path / "lock").exists()


# DNs compare without regard to case or the spaces after commas.
def test_same_dn() -> None:
    assert role.same_dn("CN=NTDS Settings,CN=DC1,DC=example", "cn=ntds settings, cn=dc1,dc=EXAMPLE")
    assert not role.same_dn("CN=NTDS Settings,CN=DC1", "CN=NTDS Settings,CN=DC2")


# A flush records what is left after every chunk: interrupted, it resumes where it
# stopped instead of starting over.
def test_flush_makes_progress(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    deleted: list[str] = []

    # Deletes keys until the 250th, then dies as a killed process would.
    def net(command: list[str]) -> int:
        if len(deleted) == 250:
            raise KeyboardInterrupt
        deleted.append(command[-1])
        return 0

    monkeypatch.setattr(netcache, "run", net)
    monkeypatch.setattr(netcache, "available", lambda gencache: True)
    pending.record(tmp_path, [f"K{number}" for number in range(500)])
    with pytest.raises(KeyboardInterrupt):
        pending.flush(tmp_path, GENCACHE)
    left = (tmp_path / pending.NAME).read_text().split()
    assert left == [f"K{number}" for number in range(pending.CHUNK, 500)]
