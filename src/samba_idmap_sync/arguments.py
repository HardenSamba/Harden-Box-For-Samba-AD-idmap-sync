"""The command line."""

from __future__ import annotations

import argparse
from pathlib import Path

from samba_idmap_sync import settings, transport

STATE_DIR = Path("/var/lib/samba-idmap-sync")
LOCK = Path("/run/samba-idmap-sync.lock")
SOCKET = Path("/run/samba-idmap-sync/serve.sock")
SIMPLE = {
    "run": "run the service loop (samba-idmap-sync.service)",
    "status": "say whether the synchronisation works (as root); exit 1 when it does not",
    "role": "print what the local directory and the configuration say about the reference",
    "serve": "print this controller's snapshot (run by the serve socket)",
    "relay": "copy the local serve socket's answer to standard output (forced SSH command)",
    "sync": "run one pass now, from the reference",
    "demote": "move CN=CONFIG to the provisional range (run by the service)",
    "check": "succeed when the holder's database is in the reference layout",
    "skip-handover": "make the next promotion go ahead without the handover",
}


# The options every command shares: the files it uses.
def add_files(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, default=settings.CONFIG,
                        help=f"the module's configuration file (default: {settings.CONFIG})")
    parser.add_argument("--idmap",
                        help="idmap.ldb to use (default: the one in Samba's private directory)")
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR,
                        help=f"state, first backup and pending cache keys (default: {STATE_DIR})")
    parser.add_argument("--lock", type=Path, default=LOCK, help=f"lock file (default: {LOCK})")
    parser.add_argument("--config-dir", type=Path, default=transport.CONFIG_DIR,
                        help=f"SSH key and known_hosts (default: {transport.CONFIG_DIR})")
    parser.add_argument("--socket", type=Path, default=SOCKET,
                        help=f"the serve socket (default: {SOCKET})")


# The commands that take more than the shared options.
def add_detailed(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    for name, text in (("verify", "print what a pass would write, and write nothing"),
                       ("apply", "run one pass from a snapshot file")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--snapshot", required=True, help="snapshot file, or - for stdin")
    pull = commands.add_parser("pull", help="run one pass now, from the given controller")
    pull.add_argument("--from", dest="source", required=True, help="the holder's host name")
    promote = commands.add_parser("promote", help="promote this controller (run by the service)")
    promote.add_argument("--from", dest="source", help="the previous holder, for the handover")
    promote.add_argument("--refuse-reference", action="store_true",
                         help="refuse a handover the previous holder serves as the reference")
    promote.add_argument("--adopt", action="store_true",
                         help="keep a database already in the reference layout as it is")
    promote.add_argument("--version", type=int, help="the role version decided on")


# Builds the parser.
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="samba-idmap-sync",
        description="Keep idmap.ldb aligned with the reference Samba controller.")
    add_files(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in SIMPLE.items():
        commands.add_parser(name, help=text)
    add_detailed(commands)
    return parser
