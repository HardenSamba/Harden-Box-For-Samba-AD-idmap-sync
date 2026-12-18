"""The commands that align this controller with the holder: verify, apply, pull, sync."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from samba_idmap_sync import context, lock, passes, pending, role, snapshot
from samba_idmap_sync.errors import SyncError

ON_HOLDER = "this controller holds the PDC emulator role; it is the reference"


# The snapshot named on the command line, - meaning standard input.
def read_snapshot(name: str) -> snapshot.Snapshot:
    text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    return snapshot.parse(text)


# Prints what a pass against a snapshot file would write, and writes nothing.
# Exits 1 on a divergence.
def verify(lp: Any, args: argparse.Namespace) -> int:
    seen = role.observe(lp)
    if seen.holds:
        raise SyncError(ON_HOLDER)
    wanted = read_snapshot(args.snapshot)
    db, _ = context.open_target(lp, args, seen.identity)
    plan = passes.plan_against(db, wanted)
    print("\n".join(plan.describe()) or "in agreement with the reference")
    return 0 if plan.is_empty() else 1


# One pass under the lock, from a snapshot file or, with no file, from the given
# host or the holder the directory names. Cache keys an interrupted pass left are
# deleted first, whatever happens next: they do not depend on the snapshot.
def follow(lp: Any, args: argparse.Namespace, host: str | None) -> int:
    with lock.exclusive(args.lock):
        pending.flush(args.state_dir, context.gencache(lp))
        seen = role.observe(lp)
        if seen.holds:
            raise SyncError(ON_HOLDER)
        snapshot_file = getattr(args, "snapshot", None)
        wanted = read_snapshot(snapshot_file) if snapshot_file else context.fetch(
            host or seen.holder, seen.settings, args)
        db, target = context.open_target(lp, args, seen.identity)
        plan = passes.apply(db, target, wanted)
    print("\n".join(plan.describe()) or "in agreement with the reference")
    return 0


# apply: one pass from a snapshot file.
def apply(lp: Any, args: argparse.Namespace) -> int:
    return follow(lp, args, None)


# pull, from the given host, and sync, from the holder the directory names.
def pull(lp: Any, args: argparse.Namespace) -> int:
    return follow(lp, args, getattr(args, "source", None))
