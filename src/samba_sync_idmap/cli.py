"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from samba_sync_idmap import errors, idmapdb, lock, passes, pending, role, snapshot
from samba_sync_idmap.arguments import build_parser
from samba_sync_idmap.errors import SyncError

ON_REFERENCE = "this controller holds the PDC emulator role; it is the reference"


# The snapshot named on the command line, - meaning standard input.
def read_snapshot(name: str) -> snapshot.Snapshot:
    text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    return snapshot.parse(text)


# Prints this controller's snapshot; only the PDC emulator holder exports.
def export(lp: Any, args: argparse.Namespace) -> int:
    if not role.holds_pdc(lp):
        raise SyncError("this controller does not hold the PDC emulator role")
    db, _ = idmapdb.open_db(args.idmap, lp)
    sys.stdout.write(snapshot.dump(passes.export(db)))
    return 0


# Prints what a pass would write, and writes nothing. Exits 1 on a divergence.
def verify(lp: Any, args: argparse.Namespace) -> int:
    if role.holds_pdc(lp):
        raise SyncError(ON_REFERENCE)
    wanted = read_snapshot(args.snapshot)
    db, _ = idmapdb.open_db(args.idmap, lp)
    plan = passes.plan_against(db, wanted)
    print("\n".join(plan.describe()) or "in agreement with the reference")
    return 0 if plan.is_empty() else 1


# Writes the difference under the lock. The cache keys an interrupted pass left are
# deleted first, whatever happens next: they do not depend on the snapshot.
def apply(lp: Any, args: argparse.Namespace) -> int:
    gencache = Path(lp.cache_path("gencache.tdb"))
    with lock.exclusive(args.lock):
        pending.flush(args.state_dir, gencache)
        if role.holds_pdc(lp):
            raise SyncError(ON_REFERENCE)
        wanted = read_snapshot(args.snapshot)
        db, path = idmapdb.open_db(args.idmap, lp)
        plan = passes.apply(db, path, wanted, args.state_dir, gencache)
    print("\n".join(plan.describe()) or "in agreement with the reference")
    return 0


# Parses arguments, loads smb.conf and dispatches to a subcommand. Every failure
# exits 2, so that 1 keeps meaning a divergence found by verify.
def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from samba.param import LoadParm

        lp = LoadParm()
        lp.load_default()
        return {"export": export, "verify": verify, "apply": apply}[args.command](lp, args)
    except Exception as failure:
        errors.report(failure)
    return 2


if __name__ == "__main__":
    sys.exit(main())
