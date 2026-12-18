"""The Samba cache entries a pass leaves stale."""

from __future__ import annotations

from collections.abc import Iterable

from samba_idmap_sync.change import Change


# The gencache keys that may hold a stale answer after the changes: the SID's
# forward entry, and both reverse entries of every identifier it had or gets. The
# new identifier counts too, since a lookup of an unowned one caches a fallback SID.
def keys(changes: Iterable[Change]) -> list[str]:
    found: list[str] = []
    for change in changes:
        found.append(f"IDMAP/SID2XID/{change.sid}")
        found += [f"IDMAP/{kind}ID2SID/{xid}" for xid in change.xids() for kind in "UG"]
    return list(dict.fromkeys(found))
