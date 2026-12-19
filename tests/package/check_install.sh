#!/bin/sh
# Checks what installing the package left on the system: the account, the SSH
# home owned by root, this controller's key, the command, the Python package,
# and units installed but not enabled. Run as root after apt-get install.
set -eu

fail() { echo "FAIL: $*" >&2; exit 1; }
mode() { stat -c '%U:%G %a' "$1"; }

getent passwd samba-idmap-sync | grep -q ':/var/lib/samba-idmap-sync-ssh:/bin/sh$' \
    || fail "account samba-idmap-sync: $(getent passwd samba-idmap-sync)"
getent group samba-idmap-sync >/dev/null || fail "no group samba-idmap-sync"
[ "$(mode /var/lib/samba-idmap-sync-ssh)" = "root:root 755" ] || fail "home"
[ "$(mode /var/lib/samba-idmap-sync-ssh/.ssh)" = "root:root 755" ] || fail ".ssh"
[ "$(mode /var/lib/samba-idmap-sync-ssh/.ssh/authorized_keys)" = "root:root 644" ] \
    || fail "authorized_keys"
[ "$(mode /etc/hardensamba/samba-idmap-sync)" = "root:root 700" ] || fail "config dir"
[ "$(mode /etc/hardensamba/samba-idmap-sync/id_ed25519)" = "root:root 600" ] || fail "key"
grep -q '^ssh-ed25519 ' /etc/hardensamba/samba-idmap-sync/id_ed25519.pub || fail "public key"
[ "$(mode /etc/hardensamba/samba-idmap-sync/known_hosts)" = "root:root 644" ] || fail "known_hosts"
samba-idmap-sync --help | grep -q skip-handover || fail "command"
(cd / && python3 -c 'import samba_idmap_sync; print(samba_idmap_sync.__file__)') \
    | grep -q '^/usr/lib/python3/dist-packages/samba_idmap_sync/' || fail "python package"
for unit in samba-idmap-sync.service samba-idmap-sync-serve.socket samba-idmap-sync-serve@.service; do
    [ -f "/usr/lib/systemd/system/$unit" ] || fail "unit $unit missing"
done
if find /etc/systemd/system -name 'samba-idmap-sync*' | grep -q .; then
    fail "a unit was enabled: $(find /etc/systemd/system -name 'samba-idmap-sync*')"
fi
[ -f /usr/share/man/man8/samba-idmap-sync.8.gz ] || fail "man page"
# Debian's default smb.conf is no domain controller's: it is left as it is.
[ -f /etc/samba/smb.conf ] || fail "no smb.conf"
if grep -qi 'idmap sync' /etc/samba/smb.conf; then
    fail "options added to a smb.conf that is no domain controller's"
fi
echo "installation OK"
