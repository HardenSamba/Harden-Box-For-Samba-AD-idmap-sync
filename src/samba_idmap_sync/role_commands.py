"""The commands of the role: role, promote, demote, check, serve."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from samba_idmap_sync import context, decide, lock, pending, reference, role, serving
from samba_idmap_sync import settings, snapshot, state
from samba_idmap_sync import transitions
from samba_idmap_sync.errors import SyncError
from samba_idmap_sync.observation import Observation

AGREE = (f"{settings.REFERENCE} and {settings.PRIORITY} in {settings.CONFIG.name} must be the "
         "same on every controller")


# Prints what the local directory says about the role, as one JSON line.
def show_role(lp: Any, args: argparse.Namespace) -> int:
    print(json.dumps(role.observe(lp, args.config).as_dict(), sort_keys=True))
    return 0


# The previous holder's snapshot. Its failure is told apart from any other, since
# only a failed handover lets the service give it up (design 5.2). When a named
# reference is involved, a previous holder that still serves a reference snapshot
# still takes itself for the reference: taking over then would make two
# references, so the promotion is refused, and not given up by the window, until
# the two agree (design 5.1). Within the PDC emulator role, such a holder has only
# not noticed the change yet, and its snapshot is the handover.
def handover(args: argparse.Namespace, seen: Observation) -> snapshot.Snapshot | None:
    if not args.source:
        return None
    try:
        given = context.fetch(args.source, seen.settings, args)
    except Exception as failure:
        raise SyncError(f"{decide.HANDOVER_FAILED} {args.source} failed: {failure}") from failure
    if args.refuse_reference and given.source == snapshot.REFERENCE:
        raise SyncError(f"{args.source} still takes itself for the reference: {AGREE}, "
                        "and every controller must have read them (role check); "
                        "samba-idmap-sync skip-handover ends the wait")
    return given


# Promotes or demotes this controller under the lock, refusing when the directory
# says otherwise, or when the role version is not the one the service decided on.
def transition(lp: Any, args: argparse.Namespace) -> int:
    with lock.exclusive(args.lock):
        seen = role.observe(lp, args.config)
        pending.flush(args.state_dir, context.gencache(lp))
        if seen.holds != (args.command == "promote"):
            raise SyncError(f"the directory does not allow a {args.command} here")
        db, target = context.open_target(lp, args, seen.identity)
        if args.command == "demote":
            transitions.demote(db, target)
            return 0
        if args.version not in (None, seen.version):
            raise SyncError(f"the role version is now {seen.version}, not {args.version}")
        transitions.promote(db, target, handover(args, seen), args.adopt, seen.version)
    return 0


# Succeeds when this controller is the reference, its database is in the
# reference layout, and, when it is a named reference, the PDC emulator holder,
# if it runs Samba, does not take itself for the reference too.
def check(lp: Any, args: argparse.Namespace) -> int:
    seen = role.observe(lp, args.config)
    db, _ = context.open_target(lp, args, seen.identity)
    if not seen.holds or not transitions.reference_layout(db):
        raise SyncError("CN=CONFIG is not the reference range, or provisional entries remain")
    rival(seen, args)
    print("the database is in the reference layout")
    return 0


# Fails when a named reference finds the Samba PDC emulator holder serving a
# reference snapshot too. A holder that cannot be reached proves nothing.
def rival(seen: Observation, args: argparse.Namespace) -> None:
    holder = seen.pdc_holder
    if seen.source != reference.SETTING or seen.pdc_windows or holder in ("", seen.self_host):
        return
    try:
        served = context.fetch(holder, seen.settings, args)
    except Exception as failure:
        print(f"the PDC emulator holder {holder} could not be asked: {failure}")
        return
    if served.source == snapshot.REFERENCE:
        raise SyncError(f"the PDC emulator holder {holder} also takes itself for the "
                        f"reference: {AGREE}")


# Prints this controller's snapshot: reference when it holds the role and its
# promotion at the current version is recorded, handover otherwise. A failure is
# also written to standard output, the only channel the caller sees.
def serve(lp: Any, args: argparse.Namespace) -> int:
    try:
        seen = role.observe(lp, args.config)
        recorded = state.load(args.state_dir)
        db, _ = context.open_target(lp, args, seen.identity)
        promoted = seen.holds and recorded.identity == seen.identity and \
            recorded.promoted_version == seen.version and transitions.reference_layout(db)
        sys.stdout.write(snapshot.dump(serving.snapshot_of(db, promoted)))
    except Exception as failure:
        print(json.dumps({"error": str(failure)}))
        raise
    return 0
