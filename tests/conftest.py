"""Shared helpers: mappings, snapshots, role readings and targets built in one line."""

from __future__ import annotations

from pathlib import Path

from samba_idmap_sync.mapping import Mapping
from samba_idmap_sync.observation import Observation
from samba_idmap_sync.settings import Settings
from samba_idmap_sync.snapshot import HANDOVER, Snapshot
from samba_idmap_sync.target import Target
from samba_idmap_sync.xidrange import REFERENCE

DOMAIN = "S-1-5-21-1-2-3"
IDENTITY = f"{DOMAIN}/0f0f0f0f-0000-4000-8000-000000000001"
GENCACHE = Path("/nonexistent/gencache.tdb")


# A domain SID with the given RID.
def sid(rid: int) -> str:
    return f"{DOMAIN}-{rid}"


# An ID_TYPE_BOTH mapping, the kind Samba allocates.
def both(rid: int, xid: int) -> Mapping:
    return Mapping(sid(rid), xid, "ID_TYPE_BOTH")


# A snapshot of the reference range holding the given mappings.
def reference(*mappings: Mapping) -> Snapshot:
    return Snapshot(REFERENCE, tuple(mappings))


# A handover snapshot holding the given mappings.
def handover(*mappings: Mapping) -> Snapshot:
    return Snapshot(REFERENCE, tuple(mappings), HANDOVER)


# A role reading: this controller is dc1, the holder is given, the last change of
# the role came from the given originator, and the reference comes from the given
# source.
def seen(holder: str, version: int = 1, originator: str | None = None,
         source: str = "pdc") -> Observation:
    return Observation(holder == "dc1", holder, version, originator, "dc1", IDENTITY,
                       Settings(), source, holder)


# The files a write involves, all under a temporary directory.
def target(directory: Path) -> Target:
    return Target(directory / "idmap.ldb", directory / "state", GENCACHE, IDENTITY)
