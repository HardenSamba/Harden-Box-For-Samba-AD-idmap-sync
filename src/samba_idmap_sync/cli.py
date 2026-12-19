"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from typing import Any

from samba_idmap_sync import configure_command, errors, follow_commands, role_commands
from samba_idmap_sync import service_commands
from samba_idmap_sync.arguments import build_parser

WITH_SAMBA: dict[str, Callable[[Any, argparse.Namespace], int]] = {
    "role": role_commands.show_role, "serve": role_commands.serve,
    "promote": role_commands.transition, "demote": role_commands.transition,
    "check": role_commands.check, "verify": follow_commands.verify,
    "apply": follow_commands.apply, "pull": follow_commands.pull, "sync": follow_commands.pull,
    "configure": configure_command.configure,
}
WITHOUT_SAMBA: dict[str, Callable[[argparse.Namespace], int]] = {
    "run": service_commands.run, "status": service_commands.status,
    "relay": service_commands.relay, "skip-handover": service_commands.skip_handover,
}


# Runs a command that reads smb.conf and Samba's databases.
def with_samba(args: argparse.Namespace) -> int:
    from samba.param import LoadParm

    lp = LoadParm()
    lp.load_default()
    return WITH_SAMBA[args.command](lp, args)


# Parses arguments and dispatches. The service loop, status, relay and
# skip-handover never import python3-samba. Every failure exits 2, so that 1 keeps
# meaning a divergence found by verify, or a problem found by status.
def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command in WITHOUT_SAMBA:
            return WITHOUT_SAMBA[args.command](args)
        return with_samba(args)
    except Exception as failure:
        errors.report(failure)
    return 2


if __name__ == "__main__":
    sys.exit(main())
