"""The reference, read from the local directory: the PDC emulator holder, or the
Samba controller the configuration file names (design 5.1)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from samba_idmap_sync import fsmometa, reference, settings
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.observation import Observation
from samba_idmap_sync.reference import Controller
from samba_idmap_sync.settings import Settings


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


# True when an NTDS Settings object holds a writable or read-only copy of the
# given domain, as its msDS-hasMasterNCs, hasMasterNCs or msDS-hasDomainNCs say.
def hosts_domain(entry: Any, domain: str) -> bool:
    return any(same_dn(str(value), domain)
               for name in ("msDS-hasMasterNCs", "hasMasterNCs", "msDS-hasDomainNCs")
               for value in (entry[name] if name in entry else ()))


# Every domain controller of this domain, by DNS host name, with whether its
# computer object says it runs Windows. The configuration partition lists the
# whole forest: an NTDS Settings object that does not hold this domain belongs to
# another domain's controller, and is left out.
def controllers(samdb: Any) -> dict[str, Controller]:
    import ldb

    domain, found = str(samdb.domain_dn()), {}
    for entry in samdb.search(base=samdb.get_config_basedn(), expression="(objectClass=nTDSDSA)",
                              attrs=["msDS-hasMasterNCs", "hasMasterNCs", "msDS-hasDomainNCs"]):
        if not hosts_domain(entry, domain):
            continue
        server = samdb.search(base=entry.dn.parent(), scope=ldb.SCOPE_BASE,
                              attrs=["dNSHostName", "serverReference"])
        if not server or "dNSHostName" not in server[0] or "serverReference" not in server[0]:
            continue
        host = str(server[0]["dNSHostName"][0]).lower()
        found[host] = Controller(host, runs_windows(samdb, str(server[0]["serverReference"][0])))
    return found


# True when a computer object of this domain says it runs Windows; False when it
# is not there yet, as before replication brings it after the server object.
def runs_windows(samdb: Any, computer: str) -> bool:
    import ldb

    try:
        shown = samdb.search(base=computer, scope=ldb.SCOPE_BASE, attrs=["operatingSystem"])
    except ldb.LdbError:
        return False
    found = shown[0].get("operatingSystem") if shown else None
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


# The reference chosen, and the settings with what is wrong with a named
# controller that was not needed added to their problems.
def chosen_with(holder: Controller, known: dict[str, Controller],
                given: Settings) -> tuple[reference.Choice, Settings]:
    chosen = reference.choose(holder, known, given)
    if chosen.problem is None:
        return chosen, given
    return chosen, replace(given, problems=(*given.problems, chosen.problem))


# Reads the role owner recorded on the domain object, the metadata of its last
# change, the domain controllers, the configuration file and this controller's
# identity (the domain SID and its NTDS Settings GUID), and chooses the reference.
# A reference named in the configuration gets a version of its own and no
# originator; a Windows originator is no previous reference either.
def observe(lp: Any, config: Path) -> Observation:
    import ldb

    samdb = open_samdb(lp)
    found = samdb.search(base=samdb.domain_dn(), scope=ldb.SCOPE_BASE,
                         attrs=["fSMORoleOwner", "replPropertyMetaData"])
    if not found or "fSMORoleOwner" not in found[0]:
        raise SyncError("the domain object has no fSMORoleOwner")
    owner, mine = str(found[0]["fSMORoleOwner"][0]), str(samdb.get_dsServiceName())
    known, holder, self_host = controllers(samdb), host_of(samdb, owner), host_of(samdb, mine)
    found_holder = known.get(holder, Controller(holder, False))
    chosen, given = chosen_with(found_holder, known, settings.read(config))
    identity = f"{samdb.get_domain_sid()}/{samdb.get_ntds_GUID()}"
    if chosen.source == reference.SETTING:
        return Observation(chosen.host == self_host, chosen.host,
                           reference.named_version(chosen.host), None, self_host, identity,
                           given, chosen.source, holder, found_holder.windows)
    version, origin_host = last_change(samdb, found[0], known)
    return Observation(same_dn(owner, mine), holder, version, origin_host, self_host,
                       identity, given, chosen.source, holder, found_holder.windows)

