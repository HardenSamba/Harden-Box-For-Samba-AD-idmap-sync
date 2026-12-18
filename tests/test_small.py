"""Cache keys and their deletion, the backup copy, durable files, the lock, DNs."""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import sid
from samba_sync_idmap import backup, cachekeys, durable, lock, netcache, pending, role
from samba_sync_idmap.change import EVICT, MODIFY, Change
from samba_sync_idmap.errors import SyncError

SRC = str(Path(__file__).resolve().parents[1] / "src")
HOLD = ("import sys, time\nfrom pathlib import Path\nfrom samba_sync_idmap import lock\n"
        "with lock.exclusive(Path(sys.argv[1])):\n    print('held', flush=True)\n"
        "    time.sleep(60)\n")


# Every key that may hold a stale answer is deleted, each once, the new identifier's too.
def test_cache_keys() -> None:
    changes = [Change(MODIFY, sid(1100), "ID_TYPE_BOTH", 3000182, 4000001),
               Change(EVICT, sid(1200), "ID_TYPE_BOTH", 4000001, None)]
    assert cachekeys.keys(changes) == [
        f"IDMAP/SID2XID/{sid(1100)}", "IDMAP/UID2SID/3000182", "IDMAP/GID2SID/3000182",
        "IDMAP/UID2SID/4000001", "IDMAP/GID2SID/4000001", f"IDMAP/SID2XID/{sid(1200)}"]


# Each key is deleted with net cache del, whatever net answers.
def test_invalidate_runs_net_per_key() -> None:
    seen: list[list[str]] = []
    assert netcache.invalidate(["A", "B"], lambda command: seen.append(command) or 1) == 2
    assert seen == [[netcache.NET, "cache", "del", "A"], [netcache.NET, "cache", "del", "B"]]


# The first copy is made once and never overwritten.
def test_backup_is_made_once(tmp_path: Path) -> None:
    source = tmp_path / "idmap.ldb"
    source.write_bytes(b"first")
    made = backup.first_copy(source, tmp_path / "state")
    source.write_bytes(b"second")
    assert made is not None and backup.first_copy(source, tmp_path / "state") is None
    assert made.read_bytes() == b"first"


# A copy that failed leaves no file under the backup's name, so the next pass tries again.
def test_failed_backup_is_not_kept(tmp_path: Path) -> None:
    with pytest.raises(SyncError, match="cannot copy"):
        backup.first_copy(tmp_path / "missing.ldb", tmp_path / "state")
    assert not (tmp_path / "state" / f"missing.ldb{backup.SUFFIX}").exists()


# Recorded keys survive until a flush deletes them from the cache, once.
def test_pending_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(netcache, "run", lambda command: seen.append(command) or 0)
    pending.record(tmp_path, ["IDMAP/SID2XID/S-1-5-7", "IDMAP/UID2SID/1"])
    assert pending.flush(tmp_path) == 2 and pending.flush(tmp_path) == 0
    assert [command[-1] for command in seen] == ["IDMAP/SID2XID/S-1-5-7", "IDMAP/UID2SID/1"]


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
