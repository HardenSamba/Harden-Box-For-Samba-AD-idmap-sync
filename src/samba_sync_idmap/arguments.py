"""The command line."""

from __future__ import annotations

import argparse
from pathlib import Path

STATE_DIR = Path("/var/lib/samba-sync-idmap")
LOCK = Path("/run/samba-sync-idmap.lock")


# Builds the parser: export on the reference, verify and apply elsewhere.
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="samba-sync-idmap",
        description="Keep idmap.ldb aligned with the PDC emulator holder.")
    parser.add_argument("--idmap", help="idmap.ldb to use (default: the one smb.conf names)")
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR,
                        help=f"where the first backup is kept (default: {STATE_DIR})")
    parser.add_argument("--lock", type=Path, default=LOCK, help=f"lock file (default: {LOCK})")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export", help="print this reference controller's snapshot")
    for name, text in (("verify", "print what a pass would write, and write nothing"),
                       ("apply", "write the difference into idmap.ldb")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--snapshot", required=True, help="snapshot file, or - for stdin")
    return parser
