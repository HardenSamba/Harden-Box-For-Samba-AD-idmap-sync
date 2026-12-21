"""The configuration file, the ssh command line and the snapshot header."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from conftest import both, handover
from samba_idmap_sync import settings, snapshot, transport
from samba_idmap_sync.errors import SyncError

ROOT = Path(__file__).resolve().parent.parent


# Reads the given text as the configuration file.
def read(tmp_path: Path, text: str) -> settings.Settings:
    path = tmp_path / "samba-idmap-sync.conf"
    path.write_text(text, encoding="utf-8")
    return settings.read(path)


# The file the package ships sets every default, and so reads as no file at all,
# without a problem.
def test_shipped_file() -> None:
    assert settings.read(ROOT / "conf" / "samba-idmap-sync.conf") == settings.Settings()


# Absent and empty options take their defaults; names are read in any case and
# spacing; a bad value is reported and replaced.
def test_read(tmp_path: Path) -> None:
    assert read(tmp_path, "") == settings.Settings()
    found = read(tmp_path, "# comment\n  ; other\nInterval = 45\nrole check=0\n"
                           "SSH   Port = 2222\nreference =\n")
    assert (found.interval_minutes, found.role_check_seconds, found.ssh_port,
            found.reference) == (45, 30, 2222, None)
    assert found.problems == ("role check = '0' is not a positive integer; 30 is used",)
    assert settings.from_dict(found.as_dict()) == found
    too_much = read(tmp_path, "ssh port = 65536\ninterval = \u00b2\nrole check = 86401\n")
    assert too_much.problems == (
        "interval = '\u00b2' is not a positive integer; 30 is used",
        "role check = '86401' is above 86400; 30 is used",
        "ssh port = '65536' is above 65535; the local sshd's port is used")
    assert too_much.ssh_port is None and settings.from_dict(too_much.as_dict()) == too_much


# A line that is no option, an unknown option and an option set twice are
# reported with their line number; the last value set is used.
def test_file_problems(tmp_path: Path) -> None:
    found = read(tmp_path, "[global]\nidmap sync:interval = 5\ninterval = 10\n"
                           "interval = 20\n")
    assert found.interval_minutes == 20
    assert found.problems == (
        "line 1: '[global]' is not 'option = value'; it is ignored",
        "line 2: 'idmap sync:interval' is not an option; it is ignored",
        "line 4: interval is set again; this value is used")


# A missing or unreadable file gives the defaults, and says why; a byte that is
# not UTF-8 spoils only its own line, and a byte order mark is left out.
def test_missing_or_unreadable(tmp_path: Path) -> None:
    missing = settings.read(tmp_path / "none.conf")
    assert missing.problems == (f"{tmp_path / 'none.conf'} does not exist; the defaults are used",)
    assert missing.interval_minutes == settings.DEFAULT_INTERVAL
    path = tmp_path / "latin1.conf"
    path.write_bytes(b"\xef\xbb\xbfreference = dc3\n# r\xe9f\xe9rence\ninterval = \xff\n")
    found = settings.read(path)
    assert (found.reference, found.problems) == (
        "dc3", ("interval = '\ufffd' is not a positive integer; 30 is used",))
    assert settings.read(tmp_path).problems[0].startswith(f"cannot read {tmp_path}: ")
    path.write_text("interval = 5\n", encoding="utf-8")
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("running as root, which reads any file")
    assert settings.read(path).problems[0].startswith(f"cannot read {path}: ")


# The named reference is kept in lower case, without a final dot; its priority is
# pdc by default, and falls back to pdc, with a reason, when it is not one of the
# two values or when no controller is named.
def test_reference_options(tmp_path: Path) -> None:
    found = read(tmp_path, "reference =  DC3.Example. \nreference priority = Reference\n")
    assert (found.reference, found.priority, found.problems) == (
        "dc3.example", settings.REFERENCE_FIRST, ())
    assert settings.from_dict(found.as_dict()) == found
    wrong = read(tmp_path, "reference = dc3.example\nreference priority = first\n")
    assert (wrong.priority, wrong.problems) == (settings.PDC_FIRST, (
        "reference priority = 'first' is neither 'pdc' nor 'reference'; 'pdc' is used",))
    alone = read(tmp_path, "reference priority = reference\n")
    assert (alone.reference, alone.priority) == (None, settings.PDC_FIRST)
    assert alone.problems == ("reference priority = 'reference' but reference is not set; "
                              "the PDC emulator holder is used",)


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


# An unset ssh port is the local sshd's, as sshd -T prints it, else 22.
def test_local_port(monkeypatch: pytest.MonkeyPatch) -> None:
    shown = "port 2222\nport 22\naddressfamily any\n"
    monkeypatch.setattr(transport.subprocess, "run", lambda *a, **k: type(
        "Done", (), {"stdout": shown})())
    assert transport.local_port() == 2222
    shown = "addressfamily any\n"
    assert transport.local_port() == transport.DEFAULT_PORT

    # Stands for an sshd that is not installed.
    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("sshd")

    monkeypatch.setattr(transport.subprocess, "run", missing)
    assert transport.local_port() == transport.DEFAULT_PORT
