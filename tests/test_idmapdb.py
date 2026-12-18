"""Reading and writing a real idmap.ldb, created in a temporary directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from conftest import both, reference, sid
from samba_sync_idmap import idmapdb, passes, writer
from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.errors import SyncError
from samba_sync_idmap.xidrange import PROVISIONAL, REFERENCE

pytest.importorskip("samba")

INIT = "dn: CN=CONFIG\ncn: CONFIG\nlowerBound: 3000000\nupperBound: 4000000\n\n"


# A fresh idmap.ldb holding CN=CONFIG, as provisioning leaves it, and the given entries.
def database(tmp_path: Path, entries: dict[int, int], next_xid: int = 3000100) -> Any:
    from samba.idmap import IDmapDB
    from samba.param import LoadParm

    db = idmapdb.open_db(str(tmp_path / "idmap.ldb"), LoadParm())
    db.add_ldif(INIT.replace("\n\n", f"\nxidNumber: {next_xid}\n\n"))
    for rid, xid in entries.items():
        db.setup_name_mapping(sid(rid), IDmapDB.TYPE_BOTH, xid)
    return db


# A relative path names a file of the current directory, not of Samba's private
# directory, where IDmapDB would otherwise look for it.
def test_relative_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from samba.param import LoadParm

    monkeypatch.chdir(tmp_path)
    idmapdb.open_db("relative.ldb", LoadParm()).add_ldif(INIT)
    assert (tmp_path / "relative.ldb").exists()


# The entries and CN=CONFIG are read back as written.
def test_reads(tmp_path: Path) -> None:
    db = database(tmp_path, {1100: 3000001, 1101: 4000002})
    assert sorted(idmapdb.mappings(db), key=lambda item: item.xid) == [
        both(1100, 3000001), both(1101, 4000002)]
    assert idmapdb.allocation(db) == Allocation(REFERENCE, 3000100)


# After a pass, the controller agrees with the reference and the next plan is empty.
def test_pass_converges(tmp_path: Path) -> None:
    db = database(tmp_path, {1100: 3000002, 1101: 3000001, 1200: 3000003})
    wanted = reference(both(1100, 3000001), both(1101, 3000002), both(1300, 3000003))
    writer.apply(db, passes.plan_against(db, wanted), lambda: None)
    assert sorted(idmapdb.mappings(db), key=lambda item: item.xid) == list(wanted.mappings)
    assert idmapdb.allocation(db) == Allocation(PROVISIONAL, PROVISIONAL.low)
    assert passes.plan_against(db, wanted).is_empty()


# An added entry stores the SID the way Samba does, so a search by SID finds it.
def test_added_sid_is_searchable(tmp_path: Path) -> None:
    db = database(tmp_path, {})
    writer.apply(db, passes.plan_against(db, reference(both(1100, 3000001))), lambda: None)
    assert len(db.search(expression=f"(objectSid={sid(1100)})")) == 1


# A failure inside the transaction leaves the database as it was.
def test_failure_rolls_back(tmp_path: Path) -> None:
    db = database(tmp_path, {1100: 3000002})

    # Fails after the transaction has started, as a failed backup would.
    def fail() -> None:
        raise OSError("disk full")

    with pytest.raises(OSError):
        writer.apply(db, passes.plan_against(db, reference(both(1100, 3000001))), fail)
    assert idmapdb.mappings(db) == [both(1100, 3000002)]


# The reference exports its reference-range entries, in identifier order.
def test_export(tmp_path: Path) -> None:
    db = database(tmp_path, {1101: 3000002, 1100: 3000001})
    db.setup_name_mapping("S-1-5-7", 1, 65534)
    assert passes.export(db) == reference(both(1100, 3000001), both(1101, 3000002))


# A reference still holding provisional entries, or allocating outside the reference
# range, has not finished a role transfer and refuses to export.
def test_export_refuses_unfinished_transfer(tmp_path: Path) -> None:
    db = database(tmp_path, {1100: 4000001})
    with pytest.raises(SyncError, match="provisional entries remain"):
        passes.export(db)
    writer.write_allocation(db, Allocation(PROVISIONAL, 4000002))
    with pytest.raises(SyncError, match="not from the reference range"):
        passes.export(db)
