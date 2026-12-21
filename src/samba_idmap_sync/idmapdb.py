"""Reading idmap.ldb through Samba's own bindings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from samba_idmap_sync.allocation import Allocation
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.mapping import Mapping
from samba_idmap_sync.xidrange import XidRange

CONFIG = "CN=CONFIG"


# Opens an existing idmap.ldb, at the given path or in Samba's private directory, and
# returns it with its absolute path. Samba's IDmapDB would resolve a relative path
# inside the private directory and create a missing file, so neither is left to it.
def open_db(path: str | None, lp: Any) -> tuple[Any, Path]:
    from samba.idmap import IDmapDB

    found = Path(path if path is not None else lp.private_path("idmap.ldb")).resolve()
    if not found.is_file():
        raise SyncError(f"no idmap database at {found}")
    return IDmapDB(url=str(found), lp=lp), found


# The first value of an attribute, refusing an entry that lacks it.
def value(message: Any, name: str) -> str:
    if name not in message:
        raise SyncError(f"{message.dn} has no {name}")
    return str(message[name][0])


# The first value of an attribute, as an integer.
def number(message: Any, name: str) -> int:
    text = value(message, name)
    if not text.isdigit():
        raise SyncError(f"{message.dn} has a {name} that is not a number: {text!r}")
    return int(text)


# Every sidMap entry. The SID is read from the entry's name, which Samba sets to it.
def mappings(db: Any) -> list[Mapping]:
    found = db.search(expression="(objectClass=sidMap)", attrs=["xidNumber", "type"])
    return [Mapping(str(entry.dn.get_rdn_value()), number(entry, "xidNumber"),
                    value(entry, "type")) for entry in found]


# The allocation state CN=CONFIG holds.
def allocation(db: Any) -> Allocation:
    import ldb

    found = db.search(base=CONFIG, scope=ldb.SCOPE_BASE,
                      attrs=["lowerBound", "upperBound", "xidNumber"])
    if not found:
        raise SyncError(f"the database has no {CONFIG}")
    config = found[0]
    bounds = XidRange(number(config, "lowerBound"), number(config, "upperBound"))
    return Allocation(bounds, number(config, "xidNumber") if "xidNumber" in config else None)
