"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from samba_sync_idmap import idmapdb, lock, passes, role, snapshot
from samba_sync_idmap.arguments import build_parser
from samba_sync_idmap.errors import SyncError


# The snapshot text named on the command line, - meaning standard input.
def read_snapshot(name: str) -> snapshot.Snapshot:
    text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    return snapshot.parse(text)


# Prints this controller's snapshot; only the PDC emulator holder exports.
def export(lp: Any, args: argparse.Namespace) -> int:
    if not role.holds_pdc(lp):
        raise SyncError("this controller does not hold the PDC emulator role")
    sys.stdout.write(snapshot.dump(passes.export(idmapdb.open_db(args.idmap, lp))))
    return 0


# Prints what a pass would write and, with apply, writes it under the lock. Both
# refuse on the PDC emulator holder, whose entries are the reference. Exits 1 when
# verify finds a divergence.
def compare(lp: Any, args: argparse.Namespace) -> int:
    if role.holds_pdc(lp):
        raise SyncError("this controller holds the PDC emulator role; it is the reference")
    wanted = read_snapshot(args.snapshot)
    with lock.exclusive(args.lock):
        db = idmapdb.open_db(args.idmap, lp)
        plan = passes.plan_against(db, wanted)
        print("\n".join(plan.describe()) or "in agreement with the reference")
        if args.command == "apply" and not plan.is_empty():
            path = Path(args.idmap or lp.private_path("idmap.ldb"))
            passes.apply(db, path, plan, args.state_dir)
    return 1 if args.command == "verify" and not plan.is_empty() else 0


# Parses arguments, loads smb.conf and dispatches to a subcommand.
def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from ldb import LdbError
    from samba.param import LoadParm

    try:
        lp = LoadParm()
        lp.load_default()
        return export(lp, args) if args.command == "export" else compare(lp, args)
    except (SyncError, OSError, json.JSONDecodeError, LdbError) as exc:
        print(f"samba-sync-idmap: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
