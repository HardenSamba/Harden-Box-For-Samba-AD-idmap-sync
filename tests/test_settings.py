"""The smb.conf options, the ssh command line and the snapshot header."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import both, handover
from samba_idmap_sync import settings, snapshot, transport
from samba_idmap_sync.errors import SyncError


# Stands for a loaded smb.conf holding the given parametric options.
class Options:
    # Keeps the options.
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    # Returns an option as LoadParm does: its text, or None when it is absent.
    def get(self, name: str) -> str | None:
        return self.values.get(name)


# Absent options take their defaults; a bad value is reported and replaced.
def test_read() -> None:
    assert settings.read(Options({})) == settings.Settings()
    found = settings.read(Options({settings.INTERVAL: "45", settings.ROLE_CHECK: "0",
                                   settings.SSH_PORT: "2222"}))
    assert (found.interval_minutes, found.role_check_seconds, found.ssh_port) == (45, 30, 2222)
    assert found.problems == ("idmap sync:role check = '0' is not a positive integer; "
                              "30 is used",)
    assert settings.from_dict(found.as_dict()) == found


# The named reference is kept in lower case, without a final dot; its priority is
# pdc by default, and falls back to pdc, with a reason, when it is not one of the
# two values or when no controller is named.
def test_reference_options() -> None:
    found = settings.read(Options({settings.REFERENCE: " DC3.Example. ",
                                   settings.PRIORITY: "Reference"}))
    assert (found.reference, found.priority, found.problems) == (
        "dc3.example", settings.REFERENCE_FIRST, ())
    assert settings.from_dict(found.as_dict()) == found
    wrong = settings.read(Options({settings.REFERENCE: "dc3.example",
                                   settings.PRIORITY: "first"}))
    assert (wrong.priority, wrong.problems) == (settings.PDC_FIRST, (
        "idmap sync:reference priority = 'first' is neither 'pdc' nor 'reference'; "
        "'pdc' is used",))
    alone = settings.read(Options({settings.PRIORITY: "reference"}))
    assert (alone.reference, alone.priority) == (None, settings.PDC_FIRST)
    assert alone.problems == ("idmap sync:reference priority = 'reference' but "
                              "idmap sync:reference is not set; the PDC emulator holder is used",)


# ssh ignores root's configuration, trusts only the module's known_hosts, uses the
# configured port and asks for the relay.
def test_ssh_command() -> None:
    line = transport.command("dc2.example", 2222, Path("/cfg"))
    assert line == [transport.SSH, "-F", "/dev/null", "-p", "2222", "-o", "BatchMode=yes",
                    "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
                    "-o", "UserKnownHostsFile=/cfg/known_hosts",
                    "-o", "GlobalKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
                    "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15",
                    "-o", "ServerAliveCountMax=4", "-i", "/cfg/id_ed25519", "-T", "--",
                    "samba-idmap-sync@dc2.example", "relay"]


# The source survives a round trip; an unknown source and a serving error are refused.
def test_snapshot_header() -> None:
    sent = handover(both(1100, 3000001))
    assert snapshot.parse(snapshot.dump(sent)) == sent
    with pytest.raises(SyncError, match="source is unknown"):
        snapshot.parse('{"format": 1, "reference": [3000000, 4000000], "source": "x"}\n')
    with pytest.raises(SyncError, match="could not serve: busy"):
        snapshot.parse('{"error": "busy"}\n')
