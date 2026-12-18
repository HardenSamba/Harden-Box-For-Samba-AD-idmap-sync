"""Whether this controller holds the PDC emulator role."""

from __future__ import annotations

from typing import Any


# Two DNs compared as the directory compares them: case and spaces after commas aside.
def same_dn(left: str, right: str) -> bool:
    return [part.strip().lower() for part in left.split(",")] == [
        part.strip().lower() for part in right.split(",")]


# True when this controller's NTDS Settings object owns the PDC emulator role,
# which is recorded on the domain object. Read from the local directory.
def holds_pdc(lp: Any) -> bool:
    import ldb
    from samba.auth import system_session
    from samba.samdb import SamDB

    samdb = SamDB(url=lp.samdb_url(), session_info=system_session(), lp=lp)
    domain = samdb.search(base=samdb.domain_dn(), scope=ldb.SCOPE_BASE,
                          attrs=["fSMORoleOwner"])[0]
    return same_dn(str(domain["fSMORoleOwner"][0]), str(samdb.get_dsServiceName()))
