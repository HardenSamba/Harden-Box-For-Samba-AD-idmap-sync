"""Which Samba controller is the reference: the PDC emulator holder, or the one
the configuration file names, decided without reading the directory (design 5.1)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.settings import CONFIG, REFERENCE, REFERENCE_FIRST, Settings

PDC = "pdc"
SETTING = "setting"
NAMED_VERSIONS = 1 << 48


# A domain controller found in the configuration partition: its DNS host name, in
# lower case, and whether it runs Windows, which has no idmap.ldb.
@dataclass(frozen=True)
class Controller:
    host: str
    windows: bool


# The reference chosen, where the choice came from (PDC or SETTING), and what is
# wrong with a named controller that was not needed this time.
@dataclass(frozen=True)
class Choice:
    host: str
    source: str
    problem: str | None = None


# True when a computer object's operatingSystem names Windows. Samba writes
# "Samba-<version>" at provisioning and may leave it unset on a joined controller;
# Windows always sets it.
def runs_windows(operating_system: str | None) -> bool:
    return (operating_system or "").strip().lower().startswith("windows")


# The named controller, refused unless it is a Samba controller of this domain.
def validated(name: str, controllers: dict[str, Controller]) -> str:
    found = controllers.get(name)
    if found is None:
        known = ", ".join(sorted(controllers)) or "none"
        raise SyncError(f"{REFERENCE} = {name} names no domain controller of this domain "
                        f"(they are: {known})")
    if found.windows:
        raise SyncError(f"{REFERENCE} = {name} is a Windows controller, which has no "
                        "idmap.ldb; name a Samba controller")
    return name


# The reference: the named controller when the settings give it priority, or when
# the PDC emulator holder runs Windows; the holder otherwise. A Windows holder with
# no controller named is a failure: there is no reference to follow. A named
# controller is checked even when the holder wins, so that a wrong name is
# reported before the day it is needed.
def choose(holder: Controller, controllers: dict[str, Controller], given: Settings) -> Choice:
    named = given.reference
    if named is not None and (given.priority == REFERENCE_FIRST or holder.windows):
        return Choice(validated(named, controllers), SETTING)
    if holder.windows:
        raise SyncError(f"the PDC emulator holder {holder.host} is a Windows controller, "
                        f"which has no idmap.ldb; set {REFERENCE} in {CONFIG.name} to a "
                        "Samba controller")
    try:
        if named is not None:
            validated(named, controllers)
    except SyncError as wrong:
        return Choice(holder.host, PDC, str(wrong))
    return Choice(holder.host, PDC)


# The role version of a named reference. It changes only when the name does, and
# never meets a version of fSMORoleOwner, which counts up from 1.
def named_version(host: str) -> int:
    digest = hashlib.sha256(host.encode("utf-8")).digest()
    return NAMED_VERSIONS + int.from_bytes(digest[:5], "big")
