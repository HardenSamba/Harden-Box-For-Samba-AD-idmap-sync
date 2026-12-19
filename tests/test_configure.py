"""The module's options added to smb.conf on installation (design 5.8)."""

from __future__ import annotations

from pathlib import Path

import pytest

from samba_idmap_sync import cli, configure_command, smbconf
from samba_idmap_sync.errors import SyncError

BEFORE = ("# site\n[global]\n\tworkgroup = TEST\n\tidmap sync : Role Check = 45\n\n"
          "[sysvol]\n\tpath = /x\n")


# The lines go at the end of [global], before the blank line and the next section.
def test_insert() -> None:
    added = smbconf.insert(BEFORE, ["\tA = 1"])
    assert added == ("# site\n[global]\n\tworkgroup = TEST\n\tidmap sync : Role Check = 45\n"
                     "\tA = 1\n\n[sysvol]\n\tpath = /x\n")
    assert smbconf.insert("[ Global ]\n", ["\tA = 1"]) == "[ Global ]\n\tA = 1\n"
    with pytest.raises(SyncError, match=r"no \[global\] section"):
        smbconf.insert("[sysvol]\n", ["\tA = 1"])


# The commented reference line is recognised, so that it is written once.
def test_reference_hint() -> None:
    assert smbconf.has_reference_hint("\t; idmap sync : reference = dc1\n")
    assert not smbconf.has_reference_hint("\tidmap sync:reference = dc1\n")
    assert smbconf.additions([], False) == []
    assert smbconf.additions([], True) == [smbconf.HEADER, smbconf.REFERENCE_HINT]


# The first run adds every absent option and keeps the one already set, also when
# written differently; the second run changes nothing. The file keeps its mode.
def test_configure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                   capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("samba")
    monkeypatch.setattr(configure_command, "local_ssh_port", lambda: 2222)
    conf = tmp_path / "smb.conf"
    conf.write_text(BEFORE, encoding="utf-8")
    conf.chmod(0o640)
    monkeypatch.setenv("SMB_CONF_PATH", str(conf))
    state_dir = ["--state-dir", str(tmp_path / "state")]
    assert cli.main([*state_dir, "configure", "--smb-conf", str(conf)]) == 0
    text = conf.read_text(encoding="utf-8")
    assert "\tidmap sync:interval = 30\n\tidmap sync:ssh port = 2222\n" in text
    assert "\tidmap sync:reference priority = pdc\n" in text
    assert smbconf.REFERENCE_HINT in text and "role check = 30" not in text
    assert text.index("[sysvol]") > text.index(smbconf.REFERENCE_HINT)
    kept = tmp_path / "state" / configure_command.BACKUP
    assert (conf.stat().st_mode & 0o777, kept.read_text(encoding="utf-8")) == (0o640, BEFORE)
    assert "samba-ad-dc needs no restart" in capsys.readouterr().out
    assert cli.main([*state_dir, "configure", "--smb-conf", str(conf)]) == 0
    assert conf.read_text(encoding="utf-8") == text
    assert "already present" in capsys.readouterr().out
