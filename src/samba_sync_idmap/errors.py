"""The single failure type this module raises."""

from __future__ import annotations


# Raised when a pass cannot proceed, carrying a reason an operator can act on.
class SyncError(RuntimeError):
    pass
