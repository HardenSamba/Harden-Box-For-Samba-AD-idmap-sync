"""The commands of the role: role, promote, demote, check, serve."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from samba_idmap_sync import context, lock, pending, role, serving, snapshot, state, transitions
from samba_idmap_sync.errors import SyncError


# Prints what the local directory says about the role, as one JSON line.
def show_role(lp: Any, args: argparse.Namespace) -> int:
    print(json.dumps(role.observe(lp).as_dict(), sort_keys=True))
    return 0


# Promotes or demotes this controller under the lock, refusing when the directory
# says otherwise. A promotion first fetches the handover, when a source is given.
def transition(lp: Any, args: argparse.Namespace) -> int:
    with lock.exclusive(args.lock):
        seen = role.observe(lp)
        pending.flush(args.state_dir, context.gencache(lp))
        db, target = context.open_target(lp, args, seen.identity)
        if seen.holds != (args.command == "promote"):
            raise SyncError(f"the directory does not allow a {args.command} here")
        if args.command == "demote":
            plan = transitions.demote(db, target)
        else:
            handover = context.fetch(args.source, seen.settings, args) if args.source else None
            plan = transitions.promote(db, target, handover, args.adopt)
    print("\n".join(plan.describe()) or "nothing to change")
    return 0


# Succeeds when this controller holds the role and its database is in the
# reference layout.
def check(lp: Any, args: argparse.Namespace) -> int:
    seen = role.observe(lp)
    db, _ = context.open_target(lp, args, seen.identity)
    if not seen.holds or not transitions.reference_layout(db):
        raise SyncError("CN=CONFIG is not the reference range, or provisional entries remain")
    print("the database is in the reference layout")
    return 0


# Prints this controller's snapshot: reference when it holds the role and its
# promotion at the current version is recorded, handover otherwise. A failure is
# also written to standard output, the only channel the caller sees.
def serve(lp: Any, args: argparse.Namespace) -> int:
    try:
        seen = role.observe(lp)
        recorded = state.load(args.state_dir)
        db, _ = context.open_target(lp, args, seen.identity)
        promoted = seen.holds and recorded.identity == seen.identity and \
            recorded.promoted_version == seen.version and transitions.reference_layout(db)
        sys.stdout.write(snapshot.dump(serving.snapshot_of(db, promoted)))
    except Exception as failure:
        print(json.dumps({"error": str(failure)}))
        raise
    return 0
