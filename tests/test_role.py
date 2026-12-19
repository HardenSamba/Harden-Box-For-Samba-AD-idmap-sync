"""Reading the reference from a directory: controllers, Windows, originators (design 5.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from samba_idmap_sync import fsmometa, reference, role, settings
from samba_idmap_sync.errors import SyncError

ldb = pytest.importorskip("ldb")

DOMAIN = "DC=example,DC=com"
CONFIG = f"CN=Configuration,{DOMAIN}"
SITE = f"CN=Servers,CN=Default-First-Site-Name,CN=Sites,{CONFIG}"
CONTROLLERS = {"DC1": "Samba-4.22.3", "DC3": None, "WIN1": "Windows Server 2022 Datacenter"}


# A directory of three controllers of this domain, dc1 and dc3 on Samba and win1
# on Windows, and one of a child domain, with the PDC emulator role on the given
# controller; this controller is dc1.
class Directory(ldb.Ldb):  # type: ignore[misc]
    # Fills the directory.
    def __init__(self, path: Path, owner: str) -> None:
        super().__init__(str(path))
        self.add({"dn": "@OPTIONS", "checkBaseOnSearch": "TRUE"})
        for container in (CONFIG, f"CN=Sites,{CONFIG}", SITE.split(",", 1)[1], SITE):
            self.add({"dn": container})
        self.add({"dn": DOMAIN, "fSMORoleOwner": settings_of(owner)})
        for name, system in CONTROLLERS.items():
            self.server(name, DOMAIN, system)
        self.server("CHILD1", f"DC=child,{DOMAIN}", None)
        self.server("NEW1", DOMAIN, None, computer=False)

    # Adds a server object, its NTDS Settings object, which holds the given domain,
    # and, in this domain, its computer object.
    def server(self, name: str, domain: str, system: str | None, computer: bool = True) -> None:
        dn = f"CN={name},OU=Domain Controllers,{domain}"
        self.add({"dn": f"CN={name},{SITE}", "dNSHostName": f"{name.lower()}.example.com",
                  "serverReference": dn})
        self.add({"dn": settings_of(name), "objectClass": "nTDSDSA",
                  "msDS-hasMasterNCs": [domain, CONFIG]})
        if domain == DOMAIN and computer:
            self.add({"dn": dn, **({"operatingSystem": system} if system else {})})

    # The domain's DN.
    def domain_dn(self) -> Any:
        return ldb.Dn(self, DOMAIN)

    # The configuration partition's DN.
    def get_config_basedn(self) -> Any:
        return ldb.Dn(self, CONFIG)

    # This controller's NTDS Settings DN.
    def get_dsServiceName(self) -> str:
        return settings_of("DC1")

    # The domain SID.
    def get_domain_sid(self) -> str:
        return "S-1-5-21-1-2-3"

    # This controller's NTDS Settings GUID.
    def get_ntds_GUID(self) -> str:
        return "0f0f0f0f-0000-4000-8000-000000000001"


# Stands for a loaded smb.conf holding the given parametric options.
class Options:
    # Keeps the options.
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    # Returns an option as LoadParm does: its text, or None when it is absent.
    def get(self, name: str) -> str | None:
        return self.values.get(name)


# The NTDS Settings DN of the named controller.
def settings_of(name: str) -> str:
    return f"CN=NTDS Settings,CN={name},{SITE}"


# Reads the reference from a directory where the role is on the given controller
# and was last changed by the other given one, with the given options.
def observe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner: str,
            options: dict[str, str], originator: str = "DC3") -> Any:
    tmp_path.mkdir(exist_ok=True)
    directory = Directory(tmp_path / "sam.ldb", owner)
    monkeypatch.setattr(role, "open_samdb", lambda lp: directory)
    monkeypatch.setattr(fsmometa, "last_change", lambda samdb, domain: (7, "invocation"))
    monkeypatch.setattr(fsmometa, "settings_dn", lambda samdb, invocation: settings_of(originator))
    return role.observe(Options(options))


# Only this domain's controllers are listed, each with whether it runs Windows; one
# whose computer object has not replicated yet counts as not Windows.
def test_controllers(tmp_path: Path) -> None:
    found = role.controllers(Directory(tmp_path / "sam.ldb", "DC1"))
    assert found == {"dc1.example.com": reference.Controller("dc1.example.com", False),
                     "dc3.example.com": reference.Controller("dc3.example.com", False),
                     "new1.example.com": reference.Controller("new1.example.com", False),
                     "win1.example.com": reference.Controller("win1.example.com", True)}


# A Samba holder is the reference, with the version and originator of the role.
def test_samba_holder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = observe(tmp_path, monkeypatch, "DC1", {})
    assert (seen.holds, seen.holder, seen.version, seen.originator, seen.source) == (
        True, "dc1.example.com", 7, "dc3.example.com", reference.PDC)


# A Windows holder needs a named controller; a named one gets its own version and
# no originator; a Windows originator is no previous reference.
def test_windows_holder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SyncError, match="win1.example.com is a Windows controller"):
        observe(tmp_path, monkeypatch, "WIN1", {})
    seen = observe(tmp_path / "again", monkeypatch, "WIN1",
                   {settings.REFERENCE: "dc3.example.com"})
    assert (seen.holds, seen.holder, seen.originator, seen.source, seen.pdc_windows) == (
        False, "dc3.example.com", None, reference.SETTING, True)
    assert seen.version == reference.named_version("dc3.example.com")
    moved = observe(tmp_path / "third", monkeypatch, "DC1", {}, originator="WIN1")
    assert moved.originator is None


# A child domain's controller is not one of this domain's; a wrong name that is
# not used is reported as a configuration problem.
def test_named_controller_of_another_domain(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SyncError, match="child1.example.com names no domain controller"):
        observe(tmp_path, monkeypatch, "WIN1", {settings.REFERENCE: "child1.example.com"})
    seen = observe(tmp_path / "again", monkeypatch, "DC1", {settings.REFERENCE: "dc9"})
    assert seen.holder == "dc1.example.com"
    assert seen.settings.problems == (
        "idmap sync:reference = dc9 names no domain controller of this domain (they are: "
        "dc1.example.com, dc3.example.com, new1.example.com, win1.example.com)",)
