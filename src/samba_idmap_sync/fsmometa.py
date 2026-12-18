"""The replication metadata of the PDC emulator role on the domain object."""

from __future__ import annotations

from typing import Any

from samba_idmap_sync.errors import SyncError

ATTRIBUTE = "fSMORoleOwner"


# The version of fSMORoleOwner and the invocation ID of the controller that made
# its last change, read from the domain object's replPropertyMetaData.
def last_change(samdb: Any, domain: Any) -> tuple[int, str]:
    from samba.dcerpc import drsblobs
    from samba.ndr import ndr_unpack

    if "replPropertyMetaData" not in domain:
        raise SyncError("the domain object has no replPropertyMetaData")
    attid = samdb.get_attid_from_lDAPDisplayName(ATTRIBUTE)
    blob = ndr_unpack(drsblobs.replPropertyMetaDataBlob, domain["replPropertyMetaData"][0])
    for entry in blob.ctr.array:
        if entry.attid == attid:
            return int(entry.version), str(entry.originating_invocation_id)
    raise SyncError(f"the domain object has no replication metadata for {ATTRIBUTE}")


# The NTDS Settings DN whose invocation ID is the given one, or None when no
# controller in the directory has it any more.
def settings_dn(samdb: Any, invocation: str) -> str | None:
    from samba.dcerpc import misc
    from samba.ndr import ndr_unpack

    found = samdb.search(base=samdb.get_config_basedn(), expression="(objectClass=nTDSDSA)",
                         attrs=["invocationId"])
    for entry in found:
        if "invocationId" in entry and str(
                ndr_unpack(misc.GUID, entry["invocationId"][0])) == invocation:
            return str(entry.dn)
    return None
