"""The single failure type this module raises, and how failures are reported."""

from __future__ import annotations

import sys
import traceback

EXPECTED = (OSError, ValueError, RuntimeError)


# Raised when a pass cannot proceed, carrying a reason an operator can act on.
class SyncError(RuntimeError):
    pass


# Prints a failure on standard error: one line for the failures an operator can act
# on, ldb's included, and the whole traceback for anything else, which is a defect.
def report(failure: Exception) -> None:
    if isinstance(failure, EXPECTED) or type(failure).__name__ == "LdbError":
        print(f"samba-idmap-sync: {failure}", file=sys.stderr)
    else:
        traceback.print_exc()
