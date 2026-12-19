"""The module's options added to smb.conf on installation (design 5.8)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from samba_idmap_sync import cli, configure_command, smbconf
from samba_idmap_sync.errors import SyncError

DC = "\tserver role = active directory domain controller\n"
BEFORE = (f"# site\n[global] ; main\n{DC}\tinterfaces = lo \\\n\t\teth0\n"
          "\tidmap sync : Role Check = 45\n\n[sysvol]\n\tpath = /x\n")


# The lines go right after the [global] header, a comment after it included, so
# that no continued value and no later section takes them; line endings are kept.
def test_insert() -> None:
    added = smbconf.insert(BEFORE, ["\tA = 1"])
    assert added == BEFORE.replace("[global] ; main\n", "[global] ; main\n\tA = 1\n")
    assert smbconf.insert("[ Global ]", ["\tA = 1"]) == "[ Global ]\n\tA = 1\n"
    assert smbconf.insert("[global]\r\n\tx = y\r\n", ["\tA = 1"]) == \
        "[global]\r\n\tA = 1\r\n\tx = y\r\n"
    with pytest.raises(SyncError, match=r"no \[global\] section"):
        smbconf.insert("[sysvol]\n", ["\tA = 1"])


# The commented reference line is recognised, and written only with options.
def test_reference_hint() -> None:
    assert smbconf.has_reference_hint("\t; idmap sync : reference = dc1\n")
    assert not smbconf.has_reference_hint("\tidmap sync:reference = dc1\n")
    assert smbconf.additions([], True) == []
    assert smbconf.additions([("a", "1")], True) == [smbconf.HEADER, "\ta = 1",
                                                      smbconf.REFERENCE_HINT]


# Runs configure on the given file, with the state under tmp_path.
def configure(tmp_path: Path, conf: Path) -> int:
    return cli.main(["--state-dir", str(tmp_path / "state"), "configure", "--smb-conf", str(conf)])


# The first run adds every absent option, keeps the one already set, also written
# differently, and writes through a symbolic link; the second run changes nothing.
# The file keeps its mode; the first copy is kept. An option set only in the file
# Samba loads by default does not count for another file.
def test_configure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                   capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("samba")
    monkeypatch.setattr(configure_command, "local_ssh_port", lambda: 2222)
    default = tmp_path / "default.conf"
    default.write_text("[global]\n\tidmap sync:interval = 12\n", encoding="utf-8")
    monkeypatch.setenv("SMB_CONF_PATH", str(default))
    real, conf = tmp_path / "real.conf", tmp_path / "smb.conf"
    real.write_text(BEFORE, encoding="utf-8")
    real.chmod(0o640)
    conf.symlink_to(real)
    assert configure(tmp_path, conf) == 0
    text = real.read_text(encoding="utf-8")
    assert conf.is_symlink() and "\tidmap sync:interval = 30\n" in text
    assert "\tidmap sync:ssh port = 2222\n\tidmap sync:reference priority = pdc\n" in text
    assert smbconf.REFERENCE_HINT in text and "role check = 30" not in text
    assert "\tinterfaces = lo \\\n\t\teth0\n" in text
    kept = tmp_path / "state" / configure_command.BACKUP
    assert (real.stat().st_mode & 0o777, kept.read_text(encoding="utf-8")) == (0o640, BEFORE)
    assert "samba-ad-dc needs no restart" in capsys.readouterr().out
    again(tmp_path, conf, text, capsys)


# Runs configure on a file that has every option: nothing changes, nothing is left.
def again(tmp_path: Path, conf: Path, text: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert configure(tmp_path, conf) == 0
    assert conf.read_text(encoding="utf-8") == text and "already present" in capsys.readouterr().out
    assert sorted(os.listdir(tmp_path)) == ["default.conf", "real.conf", "smb.conf", "state"]


# Debian's default smb.conf, before Samba is provisioned or joined, is left as it is.
def test_not_a_domain_controller(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("samba")
    conf = tmp_path / "smb.conf"
    conf.write_text("[global]\n\tserver role = standalone server\n", encoding="utf-8")
    assert configure(tmp_path, conf) == 0
    assert conf.read_text(encoding="utf-8") == "[global]\n\tserver role = standalone server\n"
    assert "not an Active Directory domain controller" in capsys.readouterr().out


# A candidate that cannot be written is removed, and the file is left as it was.
def test_failed_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("samba")
    monkeypatch.setattr(configure_command, "local_ssh_port", lambda: 22)
    conf = tmp_path / "smb.conf"
    conf.write_text(BEFORE, encoding="utf-8")

    # Fails as a full disk does.
    def full(descriptor: int, mode: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fchmod", full)
    assert configure(tmp_path, conf) == 2
    assert conf.read_text(encoding="utf-8") == BEFORE
    assert sorted(os.listdir(tmp_path)) == ["smb.conf"]
