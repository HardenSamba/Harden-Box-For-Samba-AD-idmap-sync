"""The reference, read from the local directory: the PDC emulator holder, or the
Samba controller smb.conf names (design 5.1)."""

from __future__ import annotations

from typing import Any

from samba_idmap_sync import fsmometa, reference, settings
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.observation import Observation
from samba_idmap_sync.reference import Controller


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


# Every domain controller of the forest's configuration partition that has an
# NTDS Settings object, by DNS host name, with whether its computer object says it
# runs Windows.
def controllers(samdb: Any) -> dict[str, Controller]:
    import ldb

    found: dict[str, Controller] = {}
    for entry in samdb.search(base=samdb.get_config_basedn(),
                              expression="(objectClass=nTDSDSA)", attrs=[]):
        server = samdb.search(base=entry.dn.parent(), scope=ldb.SCOPE_BASE,
                              attrs=["dNSHostName", "serverReference"])
        if not server or "dNSHostName" not in server[0]:
            continue
        host = str(server[0]["dNSHostName"][0]).lower()
        found[host] = Controller(host, runs_windows(samdb, server[0]))
    return found


# True when the computer object a server object refers to says it runs Windows;
# False when it cannot be read, as for a controller of another domain.
def runs_windows(samdb: Any, server: Any) -> bool:
    import ldb

    if "serverReference" not in server:
        return False
    try:
        computer = samdb.search(base=str(server["serverReference"][0]), scope=ldb.SCOPE_BASE,
                                attrs=["operatingSystem"])
    except ldb.LdbError:
        return False
    found = computer[0].get("operatingSystem") if computer else None
    return reference.runs_windows(None if found is None else str(found[0]))


# The local directory, opened as the system.
def open_samdb(lp: Any) -> Any:
    from samba.auth import system_session
    from samba.samdb import SamDB

    return SamDB(url=lp.samdb_url(), session_info=system_session(), lp=lp)


# The version of fSMORoleOwner and the host that made its last change, or None
# when that controller is gone or runs Windows, which cannot hand over.
def last_change(samdb: Any, domain: Any, known: dict[str, Controller]) -> tuple[
        int, str | None]:
    version, invocation = fsmometa.last_change(samdb, domain)
    origin = fsmometa.settings_dn(samdb, invocation)
    host = None if origin is None else host_of(samdb, origin)
    if host is not None and known.get(host, Controller(host, False)).windows:
        host = None
    return version, host


# Reads the role owner recorded on the domain object, the metadata of its last
# change, the domain controllers, smb.conf and this controller's identity (the
# domain SID and its NTDS Settings GUID), and chooses the reference. A reference
# named in smb.conf gets a version of its own and no originator; a Windows
# originator is no previous reference either.
def observe(lp: Any) -> Observation:
    import ldb

    samdb = open_samdb(lp)
    found = samdb.search(base=samdb.domain_dn(), scope=ldb.SCOPE_BASE,
                         attrs=["fSMORoleOwner", "replPropertyMetaData"])
    if not found or "fSMORoleOwner" not in found[0]:
        raise SyncError("the domain object has no fSMORoleOwner")
    owner, mine = str(found[0]["fSMORoleOwner"][0]), str(samdb.get_dsServiceName())
    known, given = controllers(samdb), settings.read(lp)
    holder, self_host = host_of(samdb, owner), host_of(samdb, mine)
    chosen = reference.choose(known.get(holder, Controller(holder, False)), known, given)
    identity = f"{samdb.get_domain_sid()}/{samdb.get_ntds_GUID()}"
    if chosen.source == reference.SETTING:
        return Observation(chosen.host == self_host, chosen.host,
                           reference.named_version(chosen.host), None, self_host, identity,
                           given, chosen.source, holder)
    version, origin_host = last_change(samdb, found[0], known)
    return Observation(same_dn(owner, mine), holder, version, origin_host, self_host,
                       identity, given, chosen.source, holder)

