"""Shared helpers: mappings and snapshots built in one line."""

from __future__ import annotations

from samba_sync_idmap.mapping import Mapping
from samba_sync_idmap.snapshot import Snapshot
from samba_sync_idmap.xidrange import REFERENCE

DOMAIN = "S-1-5-21-1-2-3"


# A domain SID with the given RID.
def sid(rid: int) -> str:
    return f"{DOMAIN}-{rid}"


# An ID_TYPE_BOTH mapping, the kind Samba allocates.
def both(rid: int, xid: int) -> Mapping:
    return Mapping(sid(rid), xid, "ID_TYPE_BOTH")


# A snapshot of the reference range holding the given mappings.
def reference(*mappings: Mapping) -> Snapshot:
    return Snapshot(REFERENCE, tuple(mappings))
