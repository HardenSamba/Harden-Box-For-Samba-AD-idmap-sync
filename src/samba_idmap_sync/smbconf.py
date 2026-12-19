"""Adding the module's options to smb.conf, as text, keeping every value already
set (design 5.8)."""

from __future__ import annotations

import re

from samba_idmap_sync import settings
from samba_idmap_sync.errors import SyncError

GLOBAL = re.compile(r"^\s*\[\s*global\s*\]", re.IGNORECASE)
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


# The lines to add: the options given and, with them, the commented reference line
# when asked. Nothing at all when no option is missing, so that a file with every
# option is never written again.
def additions(missing: list[tuple[str, str]], hint: bool) -> list[str]:
    if not missing:
        return []
    return [HEADER, *(f"\t{name} = {value}" for name, value in missing),
            *([REFERENCE_HINT] if hint else [])]


# The text with the lines added right after the first [global] header, which no
# line continues, and before any include: nothing already in the file moves into
# another section or onto another value. The file's own line ending is kept.
def insert(text: str, lines: list[str]) -> str:
    ending = "\r\n" if "\r\n" in text else "\n"
    rows = text.splitlines(keepends=True)
    start = next((index for index, row in enumerate(rows) if GLOBAL.match(row)), None)
    if start is None:
        raise SyncError("smb.conf has no [global] section")
    header = rows[start] if rows[start].endswith(("\n", "\r")) else rows[start] + ending
    added = "".join(line + ending for line in lines)
    return "".join(rows[:start]) + header + added + "".join(rows[start + 1:])
