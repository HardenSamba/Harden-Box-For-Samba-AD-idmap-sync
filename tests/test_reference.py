"""Which controller is the reference: the PDC emulator holder or the named one (design 5.1)."""

from __future__ import annotations

import pytest

from samba_idmap_sync import reference
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.reference import PDC, SETTING, Choice, Controller
from samba_idmap_sync.settings import PDC_FIRST, REFERENCE_FIRST, Settings

SAMBA1 = Controller("dc1.example", False)
SAMBA3 = Controller("dc3.example", False)
WINDOWS = Controller("win1.example", True)
DOMAIN = {item.host: item for item in (SAMBA1, SAMBA3, WINDOWS)}


# The settings that name the given controller with the given priority.
def naming(host: str | None, priority: str = PDC_FIRST) -> Settings:
    return Settings(reference=host, priority=priority)


# A Samba holder is the reference unless the named controller has priority.
def test_samba_holder() -> None:
    assert reference.choose(SAMBA1, DOMAIN, Settings()) == Choice("dc1.example", PDC)
    assert reference.choose(SAMBA1, DOMAIN, naming("dc3.example")) == Choice("dc1.example", PDC)
    assert reference.choose(SAMBA1, DOMAIN, naming("dc3.example", REFERENCE_FIRST)) == Choice(
        "dc3.example", SETTING)


# A Windows holder needs a named Samba controller, whatever the priority.
def test_windows_holder() -> None:
    with pytest.raises(SyncError, match="win1.example is a Windows controller.*"
                                        "set reference in samba-idmap-sync.conf"):
        reference.choose(WINDOWS, DOMAIN, Settings())
    for priority in (PDC_FIRST, REFERENCE_FIRST):
        assert reference.choose(WINDOWS, DOMAIN, naming("dc3.example", priority)) == Choice(
            "dc3.example", SETTING)


# The named controller must be a Samba controller of the domain.
def test_named_controller_is_checked() -> None:
    with pytest.raises(SyncError, match="names no domain controller.*dc1.example, dc3.example"):
        reference.choose(WINDOWS, DOMAIN, naming("dc9.example"))
    with pytest.raises(SyncError, match="win1.example is a Windows controller"):
        reference.choose(SAMBA1, DOMAIN, naming("win1.example", REFERENCE_FIRST))


# Windows is recognised from operatingSystem; Samba's value, or none, is not Windows.
def test_runs_windows() -> None:
    assert reference.runs_windows("Windows Server 2022 Datacenter")
    assert not reference.runs_windows("Samba-4.22.3")
    assert not reference.runs_windows(None)


# A named reference's version is stable, differs from host to host, and lies above
# any version of fSMORoleOwner.
def test_named_version() -> None:
    first = reference.named_version("dc3.example")
    assert first == reference.named_version("dc3.example") > reference.NAMED_VERSIONS
    assert first != reference.named_version("dc1.example")
