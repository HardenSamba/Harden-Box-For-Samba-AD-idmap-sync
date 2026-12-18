"""The smb.conf options the module reads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

INTERVAL = "idmap sync:interval"
ROLE_CHECK = "idmap sync:role check"
SSH_PORT = "idmap sync:ssh port"
DEFAULT_INTERVAL = 30
DEFAULT_ROLE_CHECK = 30
DEFAULT_SSH_PORT = 22


# The interval between passes, in minutes, between role checks, in seconds, and
# the other controllers' ssh port, with the reason for every value that fell back
# to its default.
@dataclass(frozen=True)
class Settings:
    interval_minutes: int = DEFAULT_INTERVAL
    role_check_seconds: int = DEFAULT_ROLE_CHECK
    ssh_port: int = DEFAULT_SSH_PORT
    problems: tuple[str, ...] = ()

    # The settings as plain values, for the role command's JSON line.
    def as_dict(self) -> dict[str, Any]:
        return {"interval_minutes": self.interval_minutes,
                "role_check_seconds": self.role_check_seconds,
                "ssh_port": self.ssh_port, "problems": list(self.problems)}


# One option as a positive integer, or its default and the reason it was not used.
def positive(lp: Any, name: str, default: int) -> tuple[int, str | None]:
    text = lp.get(name)
    if text is None:
        return default, None
    if not str(text).strip().isdigit() or int(str(text)) == 0:
        return default, f"{name} = {text!r} is not a positive integer; {default} is used"
    return int(str(text)), None


# Reads the options from the loaded smb.conf.
def read(lp: Any) -> Settings:
    interval, first = positive(lp, INTERVAL, DEFAULT_INTERVAL)
    role_check, second = positive(lp, ROLE_CHECK, DEFAULT_ROLE_CHECK)
    port, third = positive(lp, SSH_PORT, DEFAULT_SSH_PORT)
    return Settings(interval, role_check, port,
                    tuple(item for item in (first, second, third) if item))


# The settings found in the role command's JSON line.
def from_dict(data: dict[str, Any]) -> Settings:
    return Settings(int(data["interval_minutes"]), int(data["role_check_seconds"]),
                    int(data["ssh_port"]), tuple(str(item) for item in data["problems"]))
