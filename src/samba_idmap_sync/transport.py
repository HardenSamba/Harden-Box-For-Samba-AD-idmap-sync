"""Fetching a snapshot from another controller over SSH."""

from __future__ import annotations

import subprocess
from pathlib import Path

from samba_idmap_sync.errors import SyncError

SSH = "/usr/bin/ssh"
ACCOUNT = "samba-idmap-sync"
CONFIG_DIR = Path("/etc/hardensamba/samba-idmap-sync")
CONNECT_TIMEOUT = 15
FETCH_TIMEOUT = 300


# The ssh command line: root's own ssh configuration is left out, the peer is
# authenticated by its ed25519 host key against the module's own known_hosts,
# nothing prompts, and a dead peer is given up on.
def command(host: str, port: int, config_dir: Path = CONFIG_DIR) -> list[str]:
    return [SSH, "-F", "/dev/null", "-p", str(port), "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
            "-o", f"UserKnownHostsFile={config_dir / 'known_hosts'}",
            "-o", "GlobalKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
            "-o", f"ConnectTimeout={CONNECT_TIMEOUT}", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=4", "-i", str(config_dir / "id_ed25519"),
            "-T", "--", f"{ACCOUNT}@{host}", "relay"]


# Asks the peer for its snapshot and returns what it printed. The peer's
# authorized_keys forces the command, so the word sent is only informative.
def fetch(host: str, port: int, config_dir: Path = CONFIG_DIR) -> str:
    try:
        result = subprocess.run(command(host, port, config_dir), check=False, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise SyncError(f"{host} did not answer within {FETCH_TIMEOUT} s") from exc
    if result.returncode != 0:
        reason = result.stderr.strip().splitlines()[-1:] or [f"exit {result.returncode}"]
        raise SyncError(f"cannot fetch the snapshot from {host}: {reason[0]}")
    return result.stdout
