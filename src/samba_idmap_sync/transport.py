"""Fetching a snapshot from another controller over SSH."""

from __future__ import annotations

import subprocess
from pathlib import Path

from samba_idmap_sync.errors import SyncError

SSH = "/usr/bin/ssh"
SSHD = "/usr/sbin/sshd"
DEFAULT_PORT = 22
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


# The port the local sshd listens on, as the other controllers' port, read with
# sshd -T; 22 when it cannot be read.
def local_port() -> int:
    try:
        shown = subprocess.run([SSHD, "-T"], capture_output=True, text=True, timeout=10,
                               stdin=subprocess.DEVNULL, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return DEFAULT_PORT
    ports = [line.split()[1] for line in shown.splitlines()
             if line.startswith("port ") and line.split()[1].isdigit()]
    return int(ports[0]) if ports else DEFAULT_PORT


# Asks the peer for its snapshot and returns what it printed. The peer's
# authorized_keys forces the command, so the word sent is only informative.
def fetch(host: str, port: int | None, config_dir: Path = CONFIG_DIR) -> str:
    port = local_port() if port is None else port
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
