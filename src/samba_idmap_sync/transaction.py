"""Running work inside one ldb transaction."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

Result = TypeVar("Result")


# Runs the work inside one transaction and commits it: either everything the work
# wrote lands or nothing does. Reads made by the work see the state no other
# writer can change before the commit.
def run(db: Any, work: Callable[[], Result]) -> Result:
    db.transaction_start()
    try:
        result = work()
    except BaseException:
        db.transaction_cancel()
        raise
    db.transaction_commit()
    return result
