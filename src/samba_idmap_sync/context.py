"""What every command that touches idmap.ldb needs: the database, its files, a snapshot."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from samba_idmap_sync import idmapdb, snapshot, transport
from samba_idmap_sync.settings import Settings
from samba_idmap_sync.target import Target


# Samba's cache, where Samba's smb.conf puts it.
def gencache(lp: Any) -> Path:
    return Path(lp.cache_path("gencache.tdb"))


# Opens this controller's idmap.ldb and names the files a write to it involves.
def open_target(lp: Any, args: argparse.Namespace, identity: str) -> tuple[Any, Target]:
    db, path = idmapdb.open_db(args.idmap, lp)
    return db, Target(path, args.state_dir, gencache(lp), identity)


# The snapshot another controller serves, fetched over SSH.
def fetch(host: str, settings: Settings, args: argparse.Namespace) -> snapshot.Snapshot:
    return snapshot.parse(transport.fetch(host, settings.ssh_port, args.config_dir))


# The options a child process of the service is started with, so that it uses the
# same files as the service.
def child_options(args: argparse.Namespace) -> list[str]:
    options = ["--config", str(args.config), "--state-dir", str(args.state_dir),
               "--lock", str(args.lock),
               "--config-dir", str(args.config_dir), "--socket", str(args.socket)]
    return options + (["--idmap", args.idmap] if args.idmap else [])
