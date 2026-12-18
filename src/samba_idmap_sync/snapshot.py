"""A controller's reference-range mappings, written and read as JSON lines."""

from __future__ import annotations

import json
from dataclasses import dataclass

from samba_idmap_sync import mapping
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.mapping import Mapping
from samba_idmap_sync.xidrange import XidRange

FORMAT = 1
REFERENCE = "reference"
HANDOVER = "handover"


# A controller's mappings in the reference range, as others pull them. The source
# says whether they come from a promoted holder or are only a handover (design 5.5).
@dataclass(frozen=True)
class Snapshot:
    reference: XidRange
    mappings: tuple[Mapping, ...]
    source: str = REFERENCE


# Writes a header with the format, the range and the source, then one mapping per line.
def dump(snapshot: Snapshot) -> str:
    header = {"format": FORMAT, "reference": [snapshot.reference.low, snapshot.reference.high],
              "source": snapshot.source}
    lines = [json.dumps(header)]
    lines += [json.dumps(item.as_dict(), sort_keys=True) for item in snapshot.mappings]
    return "\n".join(lines) + "\n"


# Reads the header line: the format must be known, the range two ordered integers
# and the source one of the two dump writes. A serving failure comes as an error line.
def header(data: object) -> tuple[XidRange, str]:
    if isinstance(data, dict) and "error" in data:
        raise SyncError(f"the other controller could not serve: {data['error']}")
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise SyncError(f"not a snapshot of format {FORMAT}: {data!r}")
    bounds = data.get("reference")
    if not isinstance(bounds, list) or len(bounds) != 2 or not all(
            isinstance(bound, int) for bound in bounds) or bounds[0] > bounds[1]:
        raise SyncError(f"the snapshot's reference range is malformed: {bounds!r}")
    if data.get("source") not in (REFERENCE, HANDOVER):
        raise SyncError(f"the snapshot's source is unknown: {data.get('source')!r}")
    return XidRange(bounds[0], bounds[1]), str(data["source"])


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
    reference, source = header(json.loads(lines[0]))
    found = Snapshot(reference, tuple(mapping.from_dict(json.loads(line)) for line in lines[1:]),
                     source)
    check(found)
    return found
