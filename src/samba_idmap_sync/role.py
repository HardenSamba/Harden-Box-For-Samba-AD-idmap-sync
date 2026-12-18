"""The PDC emulator role, read from the local directory."""

from __future__ import annotations

from typing import Any

from samba_idmap_sync import fsmometa, settings
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.observation import Observation


# Two DNs compared as the directory compares them: case and spaces after commas aside.
def same_dn(left: str, right: str) -> bool:
    return [part.strip().lower() for part in left.split(",")] == [
        part.strip().lower() for part in right.split(",")]


# The DNS host name of the server object above an NTDS Settings object.
def host_of(samdb: Any, settings_dn: str) -> str:
    import ldb

    server = ldb.Dn(samdb, settings_dn).parent()
    found = samdb.search(base=server, scope=ldb.SCOPE_BASE, attrs=["dNSHostName"])
    if not found or "dNSHostName" not in found[0]:
        raise SyncError(f"{server} has no dNSHostName")
    return str(found[0]["dNSHostName"][0]).lower()


# The local directory, opened as the system.
def open_samdb(lp: Any) -> Any:
    from samba.auth import system_session
    from samba.samdb import SamDB

    return SamDB(url=lp.samdb_url(), session_info=system_session(), lp=lp)


# Reads the role owner recorded on the domain object, the metadata of its last
# change and this controller's identity: the domain SID and its NTDS Settings GUID.
def observe(lp: Any) -> Observation:
    import ldb

    samdb = open_samdb(lp)
    found = samdb.search(base=samdb.domain_dn(), scope=ldb.SCOPE_BASE,
                         attrs=["fSMORoleOwner", "replPropertyMetaData"])
    if not found or "fSMORoleOwner" not in found[0]:
        raise SyncError("the domain object has no fSMORoleOwner")
    owner, mine = str(found[0]["fSMORoleOwner"][0]), str(samdb.get_dsServiceName())
    version, invocation = fsmometa.last_change(samdb, found[0])
    origin = fsmometa.settings_dn(samdb, invocation)
    return Observation(same_dn(owner, mine), host_of(samdb, owner), version,
                       None if origin is None else host_of(samdb, origin),
                       host_of(samdb, mine),
                       f"{samdb.get_domain_sid()}/{samdb.get_ntds_GUID()}", settings.read(lp))


# True when this controller's NTDS Settings object owns the PDC emulator role.
def holds_pdc(lp: Any) -> bool:
    return observe(lp).holds
