"""The reference controller's mappings, written and read as JSON lines."""

from __future__ import annotations

import json
from dataclasses import dataclass

from samba_sync_idmap import mapping
from samba_sync_idmap.errors import SyncError
from samba_sync_idmap.mapping import Mapping
from samba_sync_idmap.xidrange import XidRange

FORMAT = 1


# The reference controller's mappings in the reference range, as the others pull them.
@dataclass(frozen=True)
class Snapshot:
    reference: XidRange
    mappings: tuple[Mapping, ...]


# Writes a header with the format and the range, then one mapping per line.
def dump(snapshot: Snapshot) -> str:
    header = {"format": FORMAT, "reference": [snapshot.reference.low, snapshot.reference.high]}
    lines = [json.dumps(header)]
    lines += [json.dumps(item.as_dict(), sort_keys=True) for item in snapshot.mappings]
    return "\n".join(lines) + "\n"


# Reads the header line: the format must be known and the range two ordered integers.
def header_range(data: object) -> XidRange:
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise SyncError(f"not a snapshot of format {FORMAT}: {data!r}")
    bounds = data.get("reference")
    if not isinstance(bounds, list) or len(bounds) != 2 or not all(
            isinstance(bound, int) for bound in bounds) or bounds[0] > bounds[1]:
        raise SyncError(f"the snapshot's reference range is malformed: {bounds!r}")
    return XidRange(bounds[0], bounds[1])


# Refuses a snapshot with a mapping outside its range, or a SID or identifier mapped twice.
def check(snapshot: Snapshot) -> None:
    outside = [item for item in snapshot.mappings if not snapshot.reference.contains(item.xid)]
    if outside:
        raise SyncError(f"{outside[0].sid} maps to {outside[0].xid}, outside the reference "
                        f"range {snapshot.reference.label()}")
    sids = [item.sid for item in snapshot.mappings]
    xids = [item.xid for item in snapshot.mappings]
    if len(set(sids)) != len(sids) or len(set(xids)) != len(xids):
        raise SyncError("the snapshot maps one SID or one identifier twice")


# Reads a snapshot written by dump, refusing anything dump would not have written.
def parse(text: str) -> Snapshot:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise SyncError("the snapshot is empty")
    reference = header_range(json.loads(lines[0]))
    found = Snapshot(reference, tuple(mapping.from_dict(json.loads(line)) for line in lines[1:]))
    check(found)
    return found
