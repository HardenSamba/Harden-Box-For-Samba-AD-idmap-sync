"""The configure command: the module's options added to smb.conf (design 5.8)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from samba_idmap_sync import durable, settings, smbconf
from samba_idmap_sync.errors import SyncError

BACKUP = "smb.conf.before-configure"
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


# smb.conf as Samba reads it, includes and all.
def loaded(path: Path) -> Any:
    from samba.param import LoadParm

    lp = LoadParm()
    lp.load(str(path))
    return lp


# Writes the new text over the file, with its owner and mode, after keeping a copy
# in the state directory.
def replace_file(path: Path, text: str, state_dir: Path) -> Path:
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = state_dir / BACKUP
    shutil.copy2(path, backup)
    status = path.stat()
    durable.write_text(path, text)
    os.chown(path, status.st_uid, status.st_gid)
    os.chmod(path, status.st_mode & 0o7777)
    return backup


# Adds every module option smb.conf does not set, with its default, and a commented
# idmap sync:reference line; keeps every value already set, also in an included
# file. The result must load with the values written, or the copy is put back.
def configure(lp: Any, args: argparse.Namespace) -> int:
    path = Path(args.smb_conf or lp.configfile)
    current = loaded(path)
    text = path.read_text(encoding="utf-8")
    missing = [(name, value) for name, value in smbconf.wanted(local_ssh_port())
               if current.get(name) is None]
    hint = current.get(settings.REFERENCE) is None and not smbconf.has_reference_hint(text)
    lines = smbconf.additions(missing, hint)
    if not lines:
        print(f"{path}: every samba-idmap-sync option is already present")
        return 0
    backup = replace_file(path, smbconf.insert(text, lines), args.state_dir)
    after = loaded(path)
    if any(after.get(name) != value for name, value in missing):
        shutil.copy2(backup, path)
        raise SyncError(f"{path} did not read back the options added; it was restored")
    for line in lines[1:]:
        print(f"{path}: added {line.strip()}")
    print(f"{path}: previous version kept as {backup}; {NO_RESTART}")
    return 0
