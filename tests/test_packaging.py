"""The Debian package agrees with the code, MODULE.yaml and the design."""

from __future__ import annotations

import re
from pathlib import Path

from samba_idmap_sync import arguments, settings, transport

ROOT = Path(__file__).resolve().parent.parent
DEBIAN = ROOT / "debian"


# The text of a file of the repository.
def text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


# One version everywhere: the changelog's latest entry, MODULE.yaml, pyproject
# and the man page.
def test_one_version() -> None:
    latest = re.match(r"samba-idmap-sync \(([^)]+)\)", text("debian/changelog"))
    assert latest is not None
    version = latest.group(1)
    assert f"\nversion: {version}\n" in text("MODULE.yaml")
    assert f'\nversion = "{version}"\n' in text("pyproject.toml")
    assert f'"samba-idmap-sync {version}"' in text("debian/samba-idmap-sync.8")


# Every unit shipped is declared in MODULE.yaml at the path the package uses,
# and runs the command where the package installs it.
def test_units() -> None:
    module = text("MODULE.yaml")
    for unit in sorted((ROOT / "systemd").iterdir()):
        assert f"    - {unit.name}\n" in module
        assert f"/usr/lib/systemd/system/{unit.name}" in module
        assert re.search(rf"systemd/{re.escape(unit.name)}\s", text("debian/rules"))
        starts = re.findall(r"^ExecStart=(\S+) ", unit.read_text(encoding="utf-8"), re.M)
        assert starts in ([], ["/usr/sbin/samba-idmap-sync"])
    assert "/lib/systemd/system/" not in module.replace("/usr/lib/systemd/system/", "")
    assert "$(PKG)/usr/sbin/samba-idmap-sync" in text("debian/rules")


# The account and its home are those the transport and the design expect: the
# account the client logs in as, a shell for the forced command, and a home
# owned by root in modes StrictModes accepts.
def test_account() -> None:
    assert re.search(rf"^u {transport.ACCOUNT} - .* /var/lib/samba-idmap-sync-ssh /bin/sh$",
                     text("debian/samba-idmap-sync.sysusers"), re.M)
    tmpfiles = text("debian/samba-idmap-sync.tmpfiles")
    for kind, path, mode in (("d", "", "0755"), ("d", "/.ssh", "0755"),
                             ("f", "/.ssh/authorized_keys", "0644")):
        assert f"{kind} /var/lib/samba-idmap-sync-ssh{path} {mode} root root -\n" in tmpfiles


# The key and known_hosts are created where the client reads them, the forced
# command documented for the other controllers is the relay, and a purge keeps
# the state directory, which holds the backup of idmap.ldb.
def test_key_and_trust() -> None:
    postinst = text("debian/samba-idmap-sync.postinst")
    assert f"DIR={transport.CONFIG_DIR}\n" in postinst
    assert '-f "$DIR/id_ed25519"' in postinst and '"$DIR/known_hosts"' in postinst
    forced = 'restrict,command="/usr/sbin/samba-idmap-sync relay"'
    assert forced in text("debian/samba-idmap-sync.8")
    removed = [line.split()[2:] for line in text("debian/samba-idmap-sync.postrm").splitlines()
               if line.strip().startswith("rm -rf")]
    assert removed and all(str(arguments.STATE_DIR) not in paths for paths in removed)


# The command runs the package without the current directory in the path.
def test_wrapper() -> None:
    assert 'exec /usr/bin/python3 -P -m samba_idmap_sync "$@"' in text(
        "debian/samba-idmap-sync.wrapper")


# An upgrade stops the units before the code is replaced and starts again those
# that ran: preinst records them where postinst reads them, and postinst reloads
# systemd first, so a changed unit file takes effect.
def test_upgrade() -> None:
    preinst, postinst = text("debian/samba-idmap-sync.preinst"), text(
        "debian/samba-idmap-sync.postinst")
    flag = "FLAG=/run/samba-idmap-sync.upgrade\n"
    assert flag in preinst and flag in postinst
    for unit in ("samba-idmap-sync.service", "samba-idmap-sync-serve.socket"):
        assert preinst.count(unit) == 2
    reload_at = postinst.index("daemon-reload")
    assert reload_at < postinst.index('deb-systemd-invoke start $(cat "$FLAG")')
    assert "ssh-keyscan -t ed25519" in text("README.md")


# The configuration file is installed where the command reads it, in the
# directory MODULE.yaml declares and the SSH key lives in, so that it is a
# conffile (contract 3.3, 3.4); nothing of the package writes smb.conf.
def test_configuration_file() -> None:
    rules = " ".join(text("debian/rules").replace("\\\n", " ").split())
    shipped = f"install -D -m 0644 conf/samba-idmap-sync.conf $(PKG){settings.CONFIG}"
    assert shipped in rules
    assert settings.CONFIG.parent == transport.CONFIG_DIR
    manifest = text("MODULE.yaml")
    assert f"config_dir: {transport.CONFIG_DIR}/" in manifest
    assert "smb.conf" not in manifest
    for script in ("postinst", "preinst", "prerm", "postrm"):
        body = text(f"debian/samba-idmap-sync.{script}")
        assert not re.search(r"(sed -i|>>?|configure --)\s*\S*smb\.conf", body), script
