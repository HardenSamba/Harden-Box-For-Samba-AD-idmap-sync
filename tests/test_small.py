"""Cache keys, cache deletion, the backup copy, the lock and DN comparison."""

from __future__ import annotations

from pathlib import Path

from conftest import sid
from samba_sync_idmap import backup, cachekeys, lock, netcache, role
from samba_sync_idmap.change import EVICT, MODIFY, Change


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


# The lock can be taken again once released.
def test_lock_is_released(tmp_path: Path) -> None:
    for _ in range(2):
        with lock.exclusive(tmp_path / "lock"):
            assert (tmp_path / "lock").exists()


# DNs compare without regard to case or the spaces after commas.
def test_same_dn() -> None:
    assert role.same_dn("CN=NTDS Settings,CN=DC1,DC=example", "cn=ntds settings, cn=dc1,dc=EXAMPLE")
    assert not role.same_dn("CN=NTDS Settings,CN=DC1", "CN=NTDS Settings,CN=DC2")
