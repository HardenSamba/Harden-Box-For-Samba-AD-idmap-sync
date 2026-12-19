#!/bin/sh
# Checks that configure adds the options to a domain controller's smb.conf, that
# a reinstallation keeps this controller's key and the trusted keys, keeps a
# value set in smb.conf, adds no option twice and leaves configure working (an
# upgrade to
# another version, and the units, are not tested here), and that a purge removes
# the key and the SSH home but keeps the state directory, which holds the copy of
# idmap.ldb taken before the first write, and the options in smb.conf.
# Run as root with the package installed; $1 is the .deb.
set -eu

fail() { echo "FAIL: $*" >&2; exit 1; }

conf=/etc/samba/smb.conf
if grep -q '^[[:space:]]*server role[[:space:]]*=' "$conf"; then
    sed -i 's/^\([[:space:]]*server role[[:space:]]*=\).*/\1 active directory domain controller/' "$conf"
else
    sed -i 's/^\[global\]$/&\n\tserver role = active directory domain controller/' "$conf"
fi
said=$(samba-idmap-sync configure) || fail "configure: $said"
printf '%s\n' "$said" | grep -q 'added idmap sync:reference priority = pdc' || fail "configure: $said"
[ -f /var/lib/samba-idmap-sync/smb.conf.before-configure ] || fail "smb.conf copy"

before=$(sha256sum /etc/hardensamba/samba-idmap-sync/id_ed25519)
echo "restrict,command=\"/usr/sbin/samba-idmap-sync relay\" ssh-ed25519 AAAA test" \
    > /var/lib/samba-idmap-sync-ssh/.ssh/authorized_keys
sed -i 's/^\([[:space:]]*idmap sync:interval =\).*/\1 45/' /etc/samba/smb.conf
apt-get install -y --reinstall "$1" >/dev/null
[ "$(sha256sum /etc/hardensamba/samba-idmap-sync/id_ed25519)" = "$before" ] || fail "key replaced"
grep -q 'AAAA test' /var/lib/samba-idmap-sync-ssh/.ssh/authorized_keys || fail "trust lost"
[ "$(grep -c 'idmap sync' /etc/samba/smb.conf)" = 5 ] || fail "smb.conf: $(grep 'idmap sync' /etc/samba/smb.conf)"
grep -q '^[[:space:]]*idmap sync:interval = 45$' /etc/samba/smb.conf || fail "interval not kept"
said=$(samba-idmap-sync configure) || fail "configure after reinstallation: $said"
printf '%s\n' "$said" | grep -q 'already present' || fail "configure after reinstallation: $said"

install -d -m 0700 /var/lib/samba-idmap-sync
echo backup > /var/lib/samba-idmap-sync/idmap.ldb.test.before-samba-idmap-sync
apt-get purge -y samba-idmap-sync >/dev/null
[ ! -e /etc/hardensamba/samba-idmap-sync ] || fail "config dir kept"
[ ! -e /var/lib/samba-idmap-sync-ssh ] || fail "SSH home kept"
[ -f /var/lib/samba-idmap-sync/idmap.ldb.test.before-samba-idmap-sync ] || fail "backup removed"
[ ! -e /usr/sbin/samba-idmap-sync ] || fail "command kept"
grep -q 'idmap sync:reference priority' /etc/samba/smb.conf || fail "smb.conf options removed"
echo "reinstallation and purge OK"
