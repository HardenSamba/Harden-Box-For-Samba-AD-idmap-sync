"""Reading idmap.ldb through Samba's own bindings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from samba_sync_idmap.allocation import Allocation
from samba_sync_idmap.mapping import Mapping
from samba_sync_idmap.xidrange import XidRange

CONFIG = "CN=CONFIG"


# Opens idmap.ldb at the given path, or where smb.conf puts it when the path is None.
# Samba's IDmapDB parses SIDs the way Samba itself stores them, but resolves a relative
# path inside the private directory, so the path is made absolute first.
def open_db(path: str | None, lp: Any) -> Any:
    from samba.idmap import IDmapDB

    return IDmapDB(url=None if path is None else str(Path(path).resolve()), lp=lp)


# The first value of an attribute, as an integer.
def number(message: Any, name: str) -> int:
    return int(str(message[name][0]))


# Every sidMap entry. The SID is read from the entry's name, which Samba sets to it.
def mappings(db: Any) -> list[Mapping]:
    found = db.search(expression="(objectClass=sidMap)", attrs=["xidNumber", "type"])
    return [Mapping(str(entry.dn.get_rdn_value()), number(entry, "xidNumber"),
                    str(entry["type"][0])) for entry in found]


# The allocation state CN=CONFIG holds.
def allocation(db: Any) -> Allocation:
    import ldb

    config = db.search(base=CONFIG, scope=ldb.SCOPE_BASE,
                       attrs=["lowerBound", "upperBound", "xidNumber"])[0]
    bounds = XidRange(number(config, "lowerBound"), number(config, "upperBound"))
    return Allocation(bounds, number(config, "xidNumber") if "xidNumber" in config else None)
