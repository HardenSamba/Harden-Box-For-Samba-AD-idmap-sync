"""Reading and writing a real idmap.ldb, created in a temporary directory."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import both, reference, sid
from samba_sync_idmap import idmapdb, netcache, passes, transaction, writer
from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.errors import SyncError
from samba_sync_idmap.xidrange import PROVISIONAL, REFERENCE

GENCACHE = Path("/nonexistent/gencache.tdb")

pytest.importorskip("samba")

INIT = ("dn: CN=CONFIG\ncn: CONFIG\nlowerBound: 3000000\nupperBound: 4000000\n"
        "xidNumber: 3000100\n\ndn: @INDEXLIST\n@IDXATTR: xidNumber\n@IDXATTR: objectSid\n\n")
WAIT = ("import sys\nfrom samba.idmap import IDmapDB\nfrom samba.param import LoadParm\n"
        "IDmapDB(url=sys.argv[1], lp=LoadParm()).setup_name_mapping("
        "'S-1-5-21-1-2-3-2001', IDmapDB.TYPE_BOTH, 3000500)\n")


# A fresh idmap.ldb laid out as provisioning leaves it, holding the given entries.
def database(path: Path, entries: dict[int, int]) -> Any:
    from samba.idmap import IDmapDB
    from samba.param import LoadParm

    db = IDmapDB(url=str(path), lp=LoadParm())
    db.add_ldif(INIT)
    for rid, xid in entries.items():
        db.setup_name_mapping(sid(rid), IDmapDB.TYPE_BOTH, xid)
    return db


# Makes net cache del a no-op that records the keys it was given.
@pytest.fixture
def cache(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(netcache, "run", lambda command: seen.append(command[-1]) or 0)
    monkeypatch.setattr(netcache, "available", lambda gencache: True)
    return seen


# A relative path names a file of the current directory, not of Samba's private
# directory, where IDmapDB would otherwise look for it.
def test_relative_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from samba.param import LoadParm

    database(tmp_path / "relative.ldb", {1100: 3000001})
    monkeypatch.chdir(tmp_path)
    db, found = idmapdb.open_db("relative.ldb", LoadParm())
    assert found == tmp_path / "relative.ldb" and idmapdb.mappings(db) == [both(1100, 3000001)]


# A missing database is an error, and no empty one is created in its place.
def test_missing_database(tmp_path: Path) -> None:
    from samba.param import LoadParm

    with pytest.raises(SyncError, match="no idmap database"):
        idmapdb.open_db(str(tmp_path / "idmap.lbd"), LoadParm())
    assert not (tmp_path / "idmap.lbd").exists()


# A database without CN=CONFIG, or an entry without an identifier, is refused with a reason.
def test_malformed_database(tmp_path: Path) -> None:
    from samba.idmap import IDmapDB
    from samba.param import LoadParm

    db = IDmapDB(url=str(tmp_path / "idmap.ldb"), lp=LoadParm())
    with pytest.raises(SyncError, match="no CN=CONFIG"):
        idmapdb.allocation(db)
    db.add_ldif(f"dn: CN={sid(1)}\nobjectClass: sidMap\ntype: ID_TYPE_BOTH\n\n")
    with pytest.raises(SyncError, match="has no xidNumber"):
        idmapdb.mappings(db)


# The entries and CN=CONFIG are read back as written.
def test_reads(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000001, 1101: 4000002})
    assert sorted(idmapdb.mappings(db), key=lambda item: item.xid) == [
        both(1100, 3000001), both(1101, 4000002)]
    assert idmapdb.allocation(db) == Allocation(REFERENCE, 3000100)


# After a pass, the controller agrees with the reference, the next plan is empty, a
# backup exists and every stale cache key was deleted.
def test_pass_converges(tmp_path: Path, cache: list[str]) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000002, 1101: 3000001, 1200: 3000003})
    wanted = reference(both(1100, 3000001), both(1101, 3000002), both(1300, 3000003))
    passes.apply(db, tmp_path / "idmap.ldb", wanted, tmp_path / "state", GENCACHE)
    assert sorted(idmapdb.mappings(db), key=lambda item: item.xid) == list(wanted.mappings)
    assert idmapdb.allocation(db) == Allocation(PROVISIONAL, PROVISIONAL.low)
    assert passes.plan_against(db, wanted).is_empty()
    assert sorted(path.name for path in (tmp_path / "state").iterdir()) == [
        "idmap.ldb.before-samba-sync-idmap"]
    assert f"IDMAP/SID2XID/{sid(1200)}" in cache and "IDMAP/GID2SID/3000003" in cache


# An added entry stores the SID in the binary form winbind writes and decodes.
def test_added_sid_is_binary(tmp_path: Path, cache: list[str]) -> None:
    from samba.dcerpc import security
    from samba.ndr import ndr_pack

    db = database(tmp_path / "idmap.ldb", {})
    passes.apply(db, tmp_path / "idmap.ldb", reference(both(1100, 3000001)), tmp_path / "s",
                 GENCACHE)
    entry = db.search(base=f"CN={sid(1100)}", scope=0, attrs=["objectSid"])[0]
    assert bytes(entry["objectSid"][0]) == ndr_pack(security.dom_sid(sid(1100)))


# A failure inside the transaction leaves the database as it was.
def test_failure_rolls_back(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000002})
    plan = passes.plan_against(db, reference(both(1100, 3000001)))

    # Writes the plan, then fails before the commit.
    def work() -> None:
        writer.write_plan(db, plan)
        raise OSError("disk full")

    with pytest.raises(OSError):
        transaction.run(db, work)
    assert idmapdb.mappings(db) == [both(1100, 3000002)]


# Taking the backup inside the transaction keeps its locks: another process that
# writes, as winbindd would, waits until the commit.
def test_backup_keeps_the_transaction_locked(tmp_path: Path, cache: list[str]) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000002})
    db.transaction_start()
    from samba_sync_idmap import backup

    backup.first_copy(tmp_path / "idmap.ldb", tmp_path / "state")
    writer_process = subprocess.Popen([sys.executable, "-c", WAIT, str(tmp_path / "idmap.ldb")])
    with pytest.raises(subprocess.TimeoutExpired):
        writer_process.wait(timeout=2)
    db.transaction_commit()
    assert writer_process.wait(timeout=30) == 0


# The reference exports its reference-range entries, in identifier order.
def test_export(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1101: 3000002, 1100: 3000001})
    db.setup_name_mapping("S-1-5-7", 1, 65534)
    assert passes.export(db) == reference(both(1100, 3000001), both(1101, 3000002))


# A reference still holding provisional entries, or allocating outside the reference
# range, has not finished a role transfer and refuses to export.
def test_export_refuses_unfinished_transfer(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 4000001})
    with pytest.raises(SyncError, match="provisional entries remain"):
        passes.export(db)
    writer.write_allocation(db, Allocation(PROVISIONAL, 4000002))
    with pytest.raises(SyncError, match="not from the reference range"):
        passes.export(db)
