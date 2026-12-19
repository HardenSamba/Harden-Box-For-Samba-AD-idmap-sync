"""The smb.conf options the module reads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

INTERVAL = "idmap sync:interval"
ROLE_CHECK = "idmap sync:role check"
SSH_PORT = "idmap sync:ssh port"
REFERENCE = "idmap sync:reference"
PRIORITY = "idmap sync:reference priority"
PDC_FIRST = "pdc"
REFERENCE_FIRST = "reference"
PRIORITIES = (PDC_FIRST, REFERENCE_FIRST)
DEFAULT_INTERVAL = 30
DEFAULT_ROLE_CHECK = 30
DEFAULT_SSH_PORT = 22


# The interval between passes, in minutes, between role checks, in seconds, the
# other controllers' ssh port, the Samba controller named as reference (lower
# case, or None) and which of the PDC emulator holder and that name wins, with the
# reason for every value that fell back to its default (design 5.1).
@dataclass(frozen=True)
class Settings:
    interval_minutes: int = DEFAULT_INTERVAL
    role_check_seconds: int = DEFAULT_ROLE_CHECK
    ssh_port: int = DEFAULT_SSH_PORT
    problems: tuple[str, ...] = ()
    reference: str | None = None
    priority: str = PDC_FIRST

    # The settings as plain values, for the role command's JSON line.
    def as_dict(self) -> dict[str, Any]:
        return {"interval_minutes": self.interval_minutes,
                "role_check_seconds": self.role_check_seconds,
                "ssh_port": self.ssh_port, "problems": list(self.problems),
                "reference": self.reference, "priority": self.priority}


# One option as a positive integer, or its default and the reason it was not used.
def positive(lp: Any, name: str, default: int) -> tuple[int, str | None]:
    text = lp.get(name)
    if text is None:
        return default, None
    if not str(text).strip().isdigit() or int(str(text)) == 0:
        return default, f"{name} = {text!r} is not a positive integer; {default} is used"
    return int(str(text)), None


# The controller named as reference, as a lower-case DNS name, or None.
def named_reference(lp: Any) -> str | None:
    text = str(lp.get(REFERENCE) or "").strip().lower().rstrip(".")
    return text or None


# Which of the PDC emulator holder and the named reference wins, or the default and
# the reason it was used.
def priority(lp: Any, named: str | None) -> tuple[str, str | None]:
    text = lp.get(PRIORITY)
    value = PDC_FIRST if text is None else str(text).strip().lower()
    if value not in PRIORITIES:
        return PDC_FIRST, (f"{PRIORITY} = {text!r} is neither {PDC_FIRST!r} nor "
                           f"{REFERENCE_FIRST!r}; {PDC_FIRST!r} is used")
    if value == REFERENCE_FIRST and named is None:
        return PDC_FIRST, (f"{PRIORITY} = {REFERENCE_FIRST!r} but {REFERENCE} is not set; "
                           "the PDC emulator holder is used")
    return value, None


# Reads the options from the loaded smb.conf.
def read(lp: Any) -> Settings:
    interval, first = positive(lp, INTERVAL, DEFAULT_INTERVAL)
    role_check, second = positive(lp, ROLE_CHECK, DEFAULT_ROLE_CHECK)
    port, third = positive(lp, SSH_PORT, DEFAULT_SSH_PORT)
    named = named_reference(lp)
    wins, fourth = priority(lp, named)
    return Settings(interval, role_check, port,
                    tuple(item for item in (first, second, third, fourth) if item),
                    named, wins)


# The settings found in the role command's JSON line.
def from_dict(data: dict[str, Any]) -> Settings:
    named = data.get("reference")
    return Settings(int(data["interval_minutes"]), int(data["role_check_seconds"]),
                    int(data["ssh_port"]), tuple(str(item) for item in data["problems"]),
                    None if named is None else str(named),
                    str(data.get("priority", PDC_FIRST)))
