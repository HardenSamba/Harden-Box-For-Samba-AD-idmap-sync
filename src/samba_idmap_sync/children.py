"""Running one command of this program in a child process."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence

ROLE_LIMIT = 60
WORK_LIMIT = 900


# Raised by the SIGTERM handler, to stop the loop wherever it waits.
class Stopping(Exception):
    pass


# The command line that runs this program again, with the service's own options.
def program(options: Sequence[str], words: Sequence[str]) -> list[str]:
    return [sys.executable, "-P", "-m", "samba_idmap_sync", *options, *words]


# The last line of a child's error output, or its exit status when it said nothing.
def reason(stderr: str, status: int | None) -> str:
    lines = [line for line in stderr.splitlines() if line.strip()]
    return lines[-1].removeprefix("samba-idmap-sync: ") if lines else f"exit status {status}"


# Runs a child to its end, killing it past its time limit or when the service stops.
# Returns whether it succeeded, its output and the reason it failed.
def run(argv: list[str], limit: int) -> tuple[bool, str, str]:
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
    try:
        out, err = child.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        child.kill()
        out, err = child.communicate()
        return False, out, f"killed after {limit} s"
    except Stopping:
        child.kill()
        child.wait()
        raise
    return child.returncode == 0, out, reason(err, child.returncode)
