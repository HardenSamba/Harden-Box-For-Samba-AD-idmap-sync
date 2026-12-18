"""One sidMap entry of idmap.ldb, and its JSON form."""

from __future__ import annotations

import re
from dataclasses import dataclass

from samba_idmap_sync.errors import SyncError

KINDS = ("ID_TYPE_UID", "ID_TYPE_GID", "ID_TYPE_BOTH")
SID = re.compile(r"S-1-\d+(-\d+)+")


# One mapping between a SID and a Unix identifier, with the kind of identifier it is.
@dataclass(frozen=True)
class Mapping:
    sid: str
    xid: int
    kind: str

    # The mapping as one JSON object, the line format of a snapshot.
    def as_dict(self) -> dict[str, object]:
        return {"sid": self.sid, "xid": self.xid, "type": self.kind}


# Reads a mapping back from its JSON object, refusing anything malformed.
def from_dict(data: object) -> Mapping:
    if not isinstance(data, dict):
        raise SyncError(f"a mapping must be a JSON object, not {data!r}")
    sid, xid, kind = data.get("sid"), data.get("xid"), data.get("type")
    if not isinstance(sid, str) or not SID.fullmatch(sid):
        raise SyncError(f"not a SID: {sid!r}")
    if not isinstance(xid, int) or isinstance(xid, bool) or xid < 0:
        raise SyncError(f"not a Unix identifier for {sid}: {xid!r}")
    if kind not in KINDS:
        raise SyncError(f"unknown mapping type for {sid}: {kind!r}")
    return Mapping(sid, xid, str(kind))
