"""The files one write to idmap.ldb involves on this controller."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


# The database written, the state directory holding its first backup and the
# pending cache keys, Samba's cache, and the identity the backup is named after.
@dataclass(frozen=True)
class Target:
    idmap: Path
    state_dir: Path
    gencache: Path
    identity: str
