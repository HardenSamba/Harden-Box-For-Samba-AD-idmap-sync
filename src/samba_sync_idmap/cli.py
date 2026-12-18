"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path
from typing import Any

from samba_sync_idmap import idmapdb, lock, passes, role, snapshot
from samba_sync_idmap.arguments import build_parser
from samba_sync_idmap.errors import SyncError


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


# Prints what a pass would write and, with apply, writes it under the lock. Both
# refuse on the PDC emulator holder, whose entries are the reference. Exits 1 when
# verify finds a divergence.
def compare(lp: Any, args: argparse.Namespace) -> int:
    if role.holds_pdc(lp):
        raise SyncError("this controller holds the PDC emulator role; it is the reference")
    wanted = read_snapshot(args.snapshot)
    db, path = idmapdb.open_db(args.idmap, lp)
    if args.command == "verify":
        plan = passes.plan_against(db, wanted)
    else:
        with lock.exclusive(args.lock):
            plan = passes.apply(db, path, wanted, args.state_dir)
    print("\n".join(plan.describe()) or "in agreement with the reference")
    return 1 if args.command == "verify" and not plan.is_empty() else 0


# Parses arguments, loads smb.conf and dispatches to a subcommand. Every failure
# exits 2, so that 1 keeps meaning a divergence found by verify.
def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from ldb import LdbError
    from samba.param import LoadParm

    try:
        lp = LoadParm()
        lp.load_default()
        return export(lp, args) if args.command == "export" else compare(lp, args)
    except (SyncError, OSError, ValueError, RuntimeError, LdbError) as exc:
        print(f"samba-sync-idmap: {exc}", file=sys.stderr)
    except Exception:
        traceback.print_exc()
    return 2


if __name__ == "__main__":
    sys.exit(main())
