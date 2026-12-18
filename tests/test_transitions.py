"""Promotion, demotion and serving on a real idmap.ldb."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from conftest import both, handover, reference, target
from samba_idmap_sync import idmapdb, netcache, serving, transitions
from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.xidrange import PROVISIONAL, REFERENCE
from test_idmapdb import database

pytest.importorskip("samba")


# Makes net cache del a no-op.
@pytest.fixture(autouse=True)
def cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(netcache, "run", lambda command: 0)
    monkeypatch.setattr(netcache, "available", lambda gencache: True)


# The entries of a database, in identifier order.
def entries(db: Any) -> list[Any]:
    return sorted(idmapdb.mappings(db), key=lambda item: item.xid)


# A demotion moves CN=CONFIG to the provisional range, above every entry there,
# and changes nothing else; a second one writes nothing.
def test_demote(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000001, 1200: 4000003})
    transitions.demote(db, target(tmp_path))
    assert idmapdb.allocation(db) == Allocation(PROVISIONAL, 4000004)
    assert entries(db) == [both(1100, 3000001), both(1200, 4000003)]
    assert transitions.demote(db, target(tmp_path)).is_empty()


# A promotion merges the handover, renumbers the provisional entries above the gap
# and leaves the database in the reference layout.
def test_promote(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000001, 1200: 4000003})
    transitions.demote(db, target(tmp_path))
    assert not transitions.reference_layout(db)
    transitions.promote(db, target(tmp_path), handover(both(1300, 3000010)), adopt=False)
    assert entries(db) == [both(1100, 3000001), both(1300, 3000010), both(1200, 3001011)]
    assert idmapdb.allocation(db) == Allocation(REFERENCE, 3001012)
    assert transitions.reference_layout(db)


# Adopting a database already in the reference layout writes nothing; without
# adopt, a promotion always opens a gap.
def test_adopt(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1100: 3000001})
    assert transitions.promote(db, target(tmp_path), None, adopt=True).is_empty()
    assert idmapdb.allocation(db) == Allocation(REFERENCE, 3000100)
    transitions.promote(db, target(tmp_path), None, adopt=False)
    assert idmapdb.allocation(db) == Allocation(REFERENCE, 3100002)


# A controller serves its reference-range entries, in identifier order, and only
# a promoted holder serves them as the reference.
def test_serving(tmp_path: Path) -> None:
    db = database(tmp_path / "idmap.ldb", {1101: 3000002, 1100: 3000001, 1200: 4000001})
    assert serving.snapshot_of(db, False) == handover(both(1100, 3000001), both(1101, 3000002))
    assert serving.snapshot_of(db, True) == reference(both(1100, 3000001), both(1101, 3000002))
