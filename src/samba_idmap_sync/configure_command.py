"""The configure command: the module's options added to smb.conf (design 5.8)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from samba_idmap_sync import durable, settings, smbconf
from samba_idmap_sync.errors import SyncError

BACKUP = "smb.conf.before-configure"
DC_ROLE = "active directory domain controller"
NO_RESTART = ("only samba-idmap-sync reads these options, at its next role check: "
              "samba-ad-dc needs no restart")


# The port the local sshd listens on, as the other controllers' port, or 22 when it
# cannot be read.
def local_ssh_port() -> int:
    try:
        shown = subprocess.run(["sshd", "-T"], capture_output=True, text=True, timeout=10,
                               check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return settings.DEFAULT_SSH_PORT
    ports = [line.split()[1] for line in shown.splitlines()
             if line.startswith("port ") and line.split()[1].isdigit()]
    return int(ports[0]) if ports else settings.DEFAULT_SSH_PORT


# A file as Samba reads it, includes and all, in a context of its own, so that
# nothing loaded before carries over.
def loaded(path: Path) -> Any:
    from samba.param import LoadParm

    return LoadParm(filename_for_non_global_lp=str(path))


# Where the copy of the file goes: the first copy keeps the file as it was before
# the module ever changed it, and later ones carry the time.
def backup_path(state_dir: Path) -> Path:
    first = state_dir / BACKUP
    return first if not first.exists() else state_dir / f"{BACKUP}.{time.strftime('%Y%m%d%H%M%S')}"


# Writes the candidate beside the file, with its owner and mode, and returns it;
# a candidate that cannot be written whole is removed.
def candidate(target: Path, data: bytes) -> Path:
    partial = target.with_name(f"{target.name}.samba-idmap-sync.partial")
    partial.unlink(missing_ok=True)
    status = target.stat()
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, status.st_mode & 0o7777)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchown(stream.fileno(), status.st_uid, status.st_gid)
            os.fchmod(stream.fileno(), status.st_mode & 0o7777)
            stream.write(data)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return partial


# Checks the candidate reads back with every option added, then keeps a copy of
# the file and puts the candidate in its place. A candidate that does not read
# back is removed, and the file is left as it was.
def publish(target: Path, partial: Path, missing: list[tuple[str, str]],
            state_dir: Path) -> Path:
    try:
        after = loaded(partial)
        if any(after.get(name) != value for name, value in missing):
            raise SyncError(f"{target} would not read back the options added; it is unchanged")
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        backup = backup_path(state_dir)
        shutil.copy2(target, backup)
        durable.publish(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return backup


# The options the loaded file does not set, and the lines that add them.
def needed(current: Any, text: str) -> tuple[list[tuple[str, str]], list[str]]:
    missing = [(name, value) for name, value in smbconf.wanted(local_ssh_port())
               if current.get(name) is None]
    hint = current.get(settings.REFERENCE) is None and not smbconf.has_reference_hint(text)
    return missing, smbconf.additions(missing, hint)


# Adds every module option smb.conf does not set, with its default, and a commented
# idmap sync:reference line; keeps every value already set, also in an included
# file. Only a domain controller's file is changed: Debian's default smb.conf is
# replaced when Samba is provisioned or joined. A symbolic link is followed and
# kept; the file keeps its line endings, owner and mode.
def configure(lp: Any, args: argparse.Namespace) -> int:
    path = Path(args.smb_conf or lp.configfile)
    target = path.resolve()
    current = loaded(target)
    if str(current.get("server role") or "").lower() != DC_ROLE:
        print(f"{path}: not an Active Directory domain controller's configuration; "
              "nothing changed. Run samba-idmap-sync configure once Samba is provisioned "
              "or joined.")
        return 0
    text = target.read_bytes().decode("utf-8", "surrogateescape")
    missing, lines = needed(current, text)
    if not lines:
        print(f"{path}: every samba-idmap-sync option is already present")
        return 0
    data = smbconf.insert(text, lines).encode("utf-8", "surrogateescape")
    backup = publish(target, candidate(target, data), missing, args.state_dir)
    for line in lines[1:]:
        print(f"{path}: added {line.strip()}")
    print(f"{path}: previous version kept as {backup}; {NO_RESTART}")
    return 0
