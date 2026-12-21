"""What the role command reads, passed from a child process to the service loop."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from samba_idmap_sync.settings import Settings
from samba_idmap_sync import settings as settings_module


# One reading of the reference from the local directory and the configuration
# file: whether this controller is it, its host name, the role version and the
# previous reference that made the last change of the role (None when unknown or
# not a Samba controller), this controller's own host name and identity, the
# configuration file's options, where the reference comes from (reference.PDC or
# reference.SETTING), the PDC emulator holder and whether it runs Windows (design
# 5.1).
@dataclass(frozen=True)
class Observation:
    holds: bool
    holder: str
    version: int
    originator: str | None
    self_host: str
    identity: str
    settings: Settings
    source: str = "pdc"
    pdc_holder: str = ""
    pdc_windows: bool = False

    # The reading as one JSON-ready mapping.
    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["settings"] = self.settings.as_dict()
        return data


# The reading from the role command's JSON line.
def from_dict(data: dict[str, Any]) -> Observation:
    return Observation(bool(data["holds"]), str(data["holder"]), int(data["version"]),
                       None if data["originator"] is None else str(data["originator"]),
                       str(data["self_host"]), str(data["identity"]),
                       settings_module.from_dict(data["settings"]),
                       str(data.get("source", "pdc")), str(data.get("pdc_holder", "")),
                       bool(data.get("pdc_windows", False)))
