"""Adding the module's options to smb.conf, as text, keeping every value already
set (design 5.8)."""

from __future__ import annotations

import re

from samba_idmap_sync import settings
from samba_idmap_sync.errors import SyncError

GLOBAL = re.compile(r"^\s*\[\s*global\s*\]\s*$", re.IGNORECASE)
SECTION = re.compile(r"^\s*\[.*\]\s*$")
COMMENTED_REFERENCE = re.compile(r"^\s*[#;]\s*idmap\s*sync\s*:\s*reference\s*=", re.IGNORECASE)
HEADER = "\t# samba-idmap-sync: options added on installation (man samba-idmap-sync)"
REFERENCE_HINT = "\t# idmap sync:reference = <DNS name of a Samba domain controller>"


# The options to write when absent, with their values: the defaults, and the given
# ssh port.
def wanted(ssh_port: int) -> list[tuple[str, str]]:
    return [(settings.INTERVAL, str(settings.DEFAULT_INTERVAL)),
            (settings.ROLE_CHECK, str(settings.DEFAULT_ROLE_CHECK)),
            (settings.SSH_PORT, str(ssh_port)),
            (settings.PRIORITY, settings.PDC_FIRST)]


# True when the text already carries the commented idmap sync:reference line.
def has_reference_hint(text: str) -> bool:
    return any(COMMENTED_REFERENCE.match(line) for line in text.splitlines())


# The lines to add: the options given, and the commented reference line when the
# reference is neither set nor already hinted at.
def additions(missing: list[tuple[str, str]], hint: bool) -> list[str]:
    lines = [f"\t{name} = {value}" for name, value in missing]
    lines += [REFERENCE_HINT] if hint else []
    return [HEADER, *lines] if lines else []


# The text with the lines added at the end of [global], after its last non-blank
# line, so that nothing set in [global] or in another section moves.
def insert(text: str, lines: list[str]) -> str:
    rows = text.splitlines()
    start = next((index for index, row in enumerate(rows) if GLOBAL.match(row)), None)
    if start is None:
        raise SyncError("smb.conf has no [global] section")
    end = next((index for index in range(start + 1, len(rows)) if SECTION.match(rows[index])),
               len(rows))
    while end > start + 1 and not rows[end - 1].strip():
        end -= 1
    return "\n".join(rows[:end] + lines + rows[end:]) + "\n"
