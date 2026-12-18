"""The snapshot format: what dump writes, parse reads back, and nothing else."""

from __future__ import annotations

import pytest

from conftest import both, reference, sid
from samba_idmap_sync import snapshot
from samba_idmap_sync.errors import SyncError

HEADER = '{"format": 1, "reference": [3000000, 4000000], "source": "reference"}\n'


# A snapshot survives being written and read back.
def test_round_trip() -> None:
    written = reference(both(1100, 3000001), both(1101, 3000002))
    assert snapshot.parse(snapshot.dump(written)) == written


# The header comes first and states the format and the range.
def test_header_first() -> None:
    assert snapshot.dump(reference()).splitlines()[0] == HEADER.strip()


# A mapping outside the reference range would let a pass write the provisional range.
def test_refuses_mapping_outside_range() -> None:
    line = f'{{"sid": "{sid(1100)}", "xid": 4000001, "type": "ID_TYPE_BOTH"}}\n'
    with pytest.raises(SyncError, match="outside the reference range"):
        snapshot.parse(HEADER + line)


# One SID twice, or one identifier twice, is not a mapping table.
@pytest.mark.parametrize("second", [(1100, 3000002), (1101, 3000001)])
def test_refuses_duplicates(second: tuple[int, int]) -> None:
    text = snapshot.dump(reference(both(1100, 3000001), both(*second)))
    with pytest.raises(SyncError, match="twice"):
        snapshot.parse(text)


# Malformed headers and entries are refused with a reason.
@pytest.mark.parametrize("text, reason", [
    ("", "empty"),
    ('{"format": 2, "reference": [3000000, 4000000]}\n', "format"),
    ('{"format": 1, "reference": [4000000, 3000000], "source": "reference"}\n',
     "malformed"),
    (HEADER + '{"sid": "S-1-x", "xid": 3000001, "type": "ID_TYPE_BOTH"}\n', "not a SID"),
    (HEADER + f'{{"sid": "{sid(1)}", "xid": true, "type": "ID_TYPE_BOTH"}}\n', "identifier"),
    (HEADER + f'{{"sid": "{sid(1)}", "xid": 3000001, "type": "BOTH"}}\n', "type"),
    (HEADER + '["not", "an", "object"]\n', "JSON object"),
])
def test_refuses_malformed(text: str, reason: str) -> None:
    with pytest.raises(SyncError, match=reason):
        snapshot.parse(text)
