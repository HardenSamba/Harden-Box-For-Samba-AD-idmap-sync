"""The commands that never import python3-samba: run, status, relay, skip-handover."""

from __future__ import annotations

import argparse
import socket
import sys
import time

from samba_idmap_sync import context, health, service, state


# Runs the service loop until SIGTERM.
def run(args: argparse.Namespace) -> int:
    return service.run(context.child_options(args), args.state_dir)


# Prints the service's state and every problem; exits 1 when there is one, and
# 2, printing no state, when the state file is missing or cannot be read.
def status(args: argparse.Namespace) -> int:
    current = state.read(args.state_dir)
    sys.stdout.write(health.report(current))
    found = health.problems(current, time.time())
    for problem in found:
        print(f"problem: {problem}")
    return 1 if found else 0


# Copies what the local serve socket answers to standard output. This is the
# command an SSH key of another controller is forced to run, unprivileged.
def relay(args: argparse.Namespace) -> int:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.connect(str(args.socket))
        channel.shutdown(socket.SHUT_WR)
        while chunk := channel.recv(65536):
            sys.stdout.buffer.write(chunk)
    sys.stdout.flush()
    return 0


# Tells the service to promote without waiting any longer for the handover.
def skip_handover(args: argparse.Namespace) -> int:
    args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    (args.state_dir / service.SKIP).touch()
    print("the next promotion skips the handover; systemctl reload samba-idmap-sync applies it")
    return 0
