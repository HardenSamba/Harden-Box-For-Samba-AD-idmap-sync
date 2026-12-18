"""Publishing a file so that it is either complete on disk or absent."""

from __future__ import annotations

import os
from pathlib import Path


# Flushes a finished file to disk, renames it to its final name and flushes the
# directory, so a crash leaves either the whole file or no file under that name.
def publish(partial: Path, final: Path) -> None:
    descriptor = os.open(partial, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(partial, final)
    directory = os.open(final.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


# Writes text to a file through publish.
def write_text(final: Path, text: str) -> None:
    final.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = final.with_name(f"{final.name}.partial")
    partial.write_text(text, encoding="utf-8")
    publish(partial, final)
