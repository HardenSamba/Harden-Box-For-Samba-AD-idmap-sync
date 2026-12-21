#!/bin/sh
# Checks that a reinstallation keeps this controller's key, the trusted keys and
# a value changed in the configuration file, and leaves smb.conf alone (an
# upgrade to another version, and the units, are not tested here), and that a
# purge removes the key, the configuration file and the SSH home but keeps the
# state directory, which holds the copy of idmap.ldb taken before the first
# write. Run as root with the package installed; $1 is the .deb.
set -eu

fail() { echo "FAIL: $*" >&2; exit 1; }

conf=/etc/hardensamba/samba-idmap-sync/samba-idmap-sync.conf
smb=$(sha256sum /etc/samba/smb.conf)
before=$(sha256sum /etc/hardensamba/samba-idmap-sync/id_ed25519)
echo "restrict,command=\"/usr/sbin/samba-idmap-sync relay\" ssh-ed25519 AAAA test" \
    > /var/lib/samba-idmap-sync-ssh/.ssh/authorized_keys
sed -i 's/^interval = .*/interval = 45/' "$conf"
apt-get install -y --reinstall -o Dpkg::Options::=--force-confold "$1" >/dev/null
[ "$(sha256sum /etc/hardensamba/samba-idmap-sync/id_ed25519)" = "$before" ] || fail "key replaced"
grep -q 'AAAA test' /var/lib/samba-idmap-sync-ssh/.ssh/authorized_keys || fail "trust lost"
grep -q '^interval = 45$' "$conf" || fail "interval not kept: $(grep '^interval' "$conf")"
[ "$(sha256sum /etc/samba/smb.conf)" = "$smb" ] || fail "smb.conf changed"

install -d -m 0700 /var/lib/samba-idmap-sync
echo backup > /var/lib/samba-idmap-sync/idmap.ldb.test.before-samba-idmap-sync
apt-get purge -y samba-idmap-sync >/dev/null
[ ! -e /etc/hardensamba/samba-idmap-sync ] || fail "config dir kept"
[ ! -e /var/lib/samba-idmap-sync-ssh ] || fail "SSH home kept"
[ -f /var/lib/samba-idmap-sync/idmap.ldb.test.before-samba-idmap-sync ] || fail "backup removed"
[ ! -e /usr/sbin/samba-idmap-sync ] || fail "command kept"
echo "reinstallation and purge OK"
