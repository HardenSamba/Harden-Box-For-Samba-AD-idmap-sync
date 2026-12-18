"""Telling systemd the service's state, without a library."""

from __future__ import annotations

import os
import socket


# Sends one notification to systemd, when the service runs under it with
# Type=notify, and does nothing otherwise.
def notify(message: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    target = "\0" + address[1:] if address.startswith("@") else address
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.connect(target)
        channel.sendall(message.encode("utf-8"))
