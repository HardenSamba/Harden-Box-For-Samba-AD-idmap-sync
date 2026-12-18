"""What the role command reads, passed from a child process to the service loop."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from samba_idmap_sync.settings import Settings
from samba_idmap_sync import settings as settings_module


# One reading of the role from the local directory: who holds it, the version and
# originator of fSMORoleOwner's last change (None when not found), this
# controller's own host name and identity, and the smb.conf options.
@dataclass(frozen=True)
class Observation:
    holds: bool
    holder: str
    version: int
    originator: str | None
    self_host: str
    identity: str
    settings: Settings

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
                       settings_module.from_dict(data["settings"]))
