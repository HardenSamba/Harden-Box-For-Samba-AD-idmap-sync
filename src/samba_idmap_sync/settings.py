"""The module's own configuration file, which Samba never reads (design 5.8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG = Path("/etc/hardensamba/samba-idmap-sync/samba-idmap-sync.conf")
INTERVAL = "interval"
ROLE_CHECK = "role check"
SSH_PORT = "ssh port"
REFERENCE = "reference"
PRIORITY = "reference priority"
OPTIONS = (INTERVAL, ROLE_CHECK, SSH_PORT, REFERENCE, PRIORITY)
PDC_FIRST = "pdc"
REFERENCE_FIRST = "reference"
PRIORITIES = (PDC_FIRST, REFERENCE_FIRST)
DEFAULT_INTERVAL = 30
DEFAULT_ROLE_CHECK = 30
MOST_MINUTES = 10080
MOST_SECONDS = 86400
MOST_PORT = 65535


# The interval between passes, in minutes, between role checks, in seconds, the
# other controllers' ssh port (None: the port the local sshd listens on), the
# Samba controller named as reference (lower case, or None) and which of the PDC
# emulator holder and that name wins, with the reason for every value that fell
# back to its default (design 5.1, 5.8).
@dataclass(frozen=True)
class Settings:
    interval_minutes: int = DEFAULT_INTERVAL
    role_check_seconds: int = DEFAULT_ROLE_CHECK
    ssh_port: int | None = None
    problems: tuple[str, ...] = ()
    reference: str | None = None
    priority: str = PDC_FIRST

    # The settings as plain values, for the role command's JSON line.
    def as_dict(self) -> dict[str, Any]:
        return {"interval_minutes": self.interval_minutes,
                "role_check_seconds": self.role_check_seconds,
                "ssh_port": self.ssh_port, "problems": list(self.problems),
                "reference": self.reference, "priority": self.priority}


# An option's name as written in the file, in lower case with single spaces.
def normal(name: str) -> str:
    return " ".join(name.split()).lower()


# Why a line is ignored: it is not "option = value", or names no option; None when
# it is read.
def refused(number: int, line: str, name: str, equals: bool) -> str | None:
    if not equals or not name:
        return f"line {number}: {line!r} is not 'option = value'; it is ignored"
    if name not in OPTIONS:
        return f"line {number}: {name!r} is not an option; it is ignored"
    return None


# The options a text sets, an empty value counting as absent, and what is wrong
# with its lines. A line is "option = value"; one that starts with # or ; is a
# comment. A line that is not an option, an unknown option, or an option set twice
# is reported; the last value set is used.
def parse(text: str) -> tuple[dict[str, str], list[str]]:
    found: dict[str, str] = {}
    problems: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        name, equals, value = stripped.partition("=")
        name = normal(name)
        wrong = refused(number, stripped, name, bool(equals))
        if wrong is None and name in found:
            problems.append(f"line {number}: {name} is set again; this value is used")
        problems += [wrong] if wrong else []
        found.update({} if wrong else {name: value.strip()})
    return {name: value for name, value in found.items() if value}, problems


# Why an option's text is not a positive integer of at most the given top, or None.
def wrong_number(name: str, text: str, top: int) -> str | None:
    if not (text.isascii() and text.isdigit()) or int(text) == 0:
        return f"{name} = {text!r} is not a positive integer"
    return f"{name} = {text!r} is above {top}" if int(text) > top else None


# One option as a positive integer of at most the given top, or its default and
# the reason it was not used.
def positive(options: Mapping[str, str], name: str, default: int,
             top: int) -> tuple[int, str | None]:
    text = options.get(name)
    wrong = None if text is None else wrong_number(name, text, top)
    if text is None or wrong is not None:
        return default, None if wrong is None else f"{wrong}; {default} is used"
    return int(text), None


# The ssh port, or None for the local sshd's, and the reason a value was not used.
def port(options: Mapping[str, str]) -> tuple[int | None, str | None]:
    text = options.get(SSH_PORT)
    wrong = None if text is None else wrong_number(SSH_PORT, text, MOST_PORT)
    if text is None or wrong is not None:
        return None, None if wrong is None else f"{wrong}; the local sshd's port is used"
    return int(text), None


# The controller named as reference, as a lower-case DNS name, or None.
def named_reference(options: Mapping[str, str]) -> str | None:
    text = options.get(REFERENCE, "").strip().lower().rstrip(".")
    return text or None


# Which of the PDC emulator holder and the named reference wins, or the default and
# the reason it was used.
def priority(options: Mapping[str, str], named: str | None) -> tuple[str, str | None]:
    text = options.get(PRIORITY)
    value = PDC_FIRST if text is None else text.lower()
    if value not in PRIORITIES:
        return PDC_FIRST, (f"{PRIORITY} = {text!r} is neither {PDC_FIRST!r} nor "
                           f"{REFERENCE_FIRST!r}; {PDC_FIRST!r} is used")
    if value == REFERENCE_FIRST and named is None:
        return PDC_FIRST, (f"{PRIORITY} = {REFERENCE_FIRST!r} but {REFERENCE} is not set; "
                           "the PDC emulator holder is used")
    return value, None


# The settings from the options found, with the problems of the file before those
# of the values.
def from_options(options: Mapping[str, str], found: list[str]) -> Settings:
    interval, first = positive(options, INTERVAL, DEFAULT_INTERVAL, MOST_MINUTES)
    role_check, second = positive(options, ROLE_CHECK, DEFAULT_ROLE_CHECK, MOST_SECONDS)
    ssh, third = port(options)
    named = named_reference(options)
    wins, fourth = priority(options, named)
    return Settings(interval, role_check, ssh,
                    tuple(found + [item for item in (first, second, third, fourth) if item]),
                    named, wins)


# Reads the configuration file. A file that is missing or cannot be read gives the
# defaults, with the reason. A byte that is not UTF-8 spoils only its own line, and
# a byte order mark is left out.
def read(path: Path) -> Settings:
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return Settings(problems=(f"{path} does not exist; the defaults are used",))
    except OSError as failure:
        return Settings(problems=(f"cannot read {path}: {failure}; the defaults are used",))
    options, found = parse(text)
    return from_options(options, found)


# The settings found in the role command's JSON line.
def from_dict(data: dict[str, Any]) -> Settings:
    named, ssh = data.get("reference"), data.get("ssh_port")
    return Settings(int(data["interval_minutes"]), int(data["role_check_seconds"]),
                    None if ssh is None else int(ssh),
                    tuple(str(item) for item in data["problems"]),
                    None if named is None else str(named),
                    str(data.get("priority", PDC_FIRST)))
