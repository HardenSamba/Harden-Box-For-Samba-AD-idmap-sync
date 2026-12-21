# samba-idmap-sync

> Keeps `idmap.ldb` on every Samba domain controller aligned with a reference
> Samba controller, the PDC emulator holder by default, entry by entry and
> without restarting Samba.

**Requires: a running Samba Active Directory domain controller, on Debian
stable, and a SYSVOL replicator that carries POSIX ACLs.**

## Why

Samba stores the Windows permissions of a SYSVOL file twice: as the NT security
descriptor, in the `security.NTACL` extended attribute, and as a POSIX owner,
group and ACL with Unix identifiers. On a domain controller the translation
between the two lives in `/var/lib/samba/private/idmap.ldb`, and each controller
fills its own copy independently. The same group can be 3000017 on one
controller and 3000042 on another.

A replicator that copies POSIX ACLs as they are therefore writes identifiers
that mean other principals on the destination. The usual ways round it each cost
something:

- `samba-tool ntacl sysvolreset` after every pass discards the ACLs set only on
  files and sub-folders;
- copying `idmap.ldb` from the PDC emulator holder replaces the file, so Samba
  must be restarted every time;
- RFC 2307 attributes need an identifier managed for every principal, and
  well-known SIDs still come from `idmap.ldb`.

This module updates the entries of `idmap.ldb` from the PDC emulator holder
instead of replacing the file, so no restart is needed, and it repairs the
SYSVOL files whose mappings changed without resetting their permissions.

## Status

**Early development, version 0.2.0. Not ready for production use.**

What exists today, tested offline against throwaway databases:

- `samba-idmap-sync.service` runs on every domain controller. Every 30 seconds
  it reads, in the local directory, who holds the PDC emulator role and the
  version of the last role change, and acts on it:
  - on the holder, it promotes the database once (handover from the previous
    holder, renumbering of provisional entries, reference range), then checks
    it every interval;
  - on every other controller, it moves the allocation to the provisional range
    and pulls the holder's mappings over SSH every interval.
- `samba-idmap-sync-serve.socket` answers the other controllers' requests, one
  root `serve` per connection, reached through an SSH account forced to run the
  unprivileged `relay`.
- `samba-idmap-sync status` says whether the synchronisation works: `OK` (exit
  0), `WAITING` during the first 10 minutes after a start or a role change
  (exit 0), or `FAILING` with the number of errors and each one (exit 1);
  problems of the configuration file follow as `warning:` lines.
- `samba-idmap-sync verify --snapshot FILE` prints what a pass would write and
  writes nothing; `apply --snapshot FILE` and `sync` run one pass by hand.

- A Debian package installs the command, the units (disabled), the account
  other controllers reach over SSH and this controller's SSH key.

What is **not** built yet: the SYSVOL repair, and the commands that record host
keys and check the SSH trust between controllers. On env200-dc1, the role
reading, `serve` and `check` were run read-only against a copy of `idmap.ldb`;
the service loop, the SSH transport and a role transfer have not run on a
domain controller yet.

The mechanism the pass rests on was checked on a running domain controller.
The design, those results and what is still unchecked are in
[docs/design.md](docs/design.md).

## How it is meant to work

- The controller that holds the PDC emulator role is the reference. It keeps the
  default identifier range, 3000000 to 4000000. When that controller runs
  Windows, which has no `idmap.ldb`, the `reference` option must name a Samba
  controller instead, or nothing is synchronised and the error is reported;
  `reference priority = reference` makes the named controller the reference
  even when the holder runs Samba.
- Every other controller allocates its own identifiers in a separate
  provisional range, 4000001 to 5000000, so it never collides with the
  reference.
- A systemd service, `samba-idmap-sync.service`, runs on every domain
  controller and starts with Samba. It reads the role every 30 seconds, so a
  controller that becomes or stops being the PDC emulator holder changes
  behaviour on its own. Every 30 minutes by default, each controller other than
  the reference pulls the reference's mappings over SSH and applies the
  difference to its `idmap.ldb` in one transaction.
- The cache entries of the changed mappings are invalidated, and the SYSVOL
  files that carried an old identifier get their POSIX ACL recomputed from their
  stored NT descriptor.

The interval, in minutes, the role-check period, in seconds, the SSH port and
the reference are set in the module's own file,
`/etc/hardensamba/samba-idmap-sync/samba-idmap-sync.conf`, which the package
installs with the defaults and keeps on upgrade. Samba never reads it, and the
module does not read its settings from `smb.conf`. The file is read again at
every role check: a change needs no restart.

```ini
interval = 30
role check = 30
ssh port =
reference =
reference priority = pdc
```

An empty `ssh port` is the port the local sshd listens on, else 22.

Every controller must carry the same `reference` and `reference priority`.
Versions 0.3 and earlier read these settings as `idmap sync:` options of
`smb.conf`; they are no longer read and are not carried over. On upgrade, the
package lists those it finds, to be set again in the new file and deleted from
`smb.conf`, except `idmap sync:ssh port` while `samba-sysvol-pull` takes it as
its default port.

## Installation

**From the APT archive.** Final releases are published in a signed APT archive,
served from the `gh-pages` branch of this repository through GitHub Pages, for
Debian 13 (`trixie`). A release still marked as a prerelease is not published
there: install it from its `.deb` (below). The key that signs the archive has
this fingerprint, and expires in December 2031:

```text
184F0008422B0243A01277A85F38FEA729531C76
```

As root, fetch the key and print its fingerprint:

```sh
apt install ca-certificates curl gpg
curl -fsSLo /tmp/hardensamba-samba-idmap-sync.gpg https://hardensamba.github.io/Harden-Box-For-Samba-AD-idmap-sync/hardensamba-samba-idmap-sync.gpg
gpg --show-keys --with-colons /tmp/hardensamba-samba-idmap-sync.gpg | awk -F: '/^fpr:/ { print $10; exit }'
```

Go on only if it prints the fingerprint above; otherwise delete the file and
install nothing from the archive. Then add the archive once, and `apt upgrade`
brings each new release:

```sh
install -m 0644 /tmp/hardensamba-samba-idmap-sync.gpg /usr/share/keyrings/hardensamba-samba-idmap-sync.gpg
echo "deb [signed-by=/usr/share/keyrings/hardensamba-samba-idmap-sync.gpg] https://hardensamba.github.io/Harden-Box-For-Samba-AD-idmap-sync trixie main" \
  > /etc/apt/sources.list.d/samba-idmap-sync.list
apt update
apt install samba-idmap-sync
```

**A controller set up before the repository was renamed** still names
`https://hardensamba.github.io/samba-idmap-sync`, which GitHub Pages no longer
serves, so `apt update` fails on that source. The archive and its key are the
same; only the address moved. As root, point the existing entry at the new
address:

```sh
sed -i 's|https://hardensamba.github.io/samba-idmap-sync|https://hardensamba.github.io/Harden-Box-For-Samba-AD-idmap-sync|' /etc/apt/sources.list.d/samba-idmap-sync.list
apt update
```

**From a release's `.deb`**, on every domain controller, from the file attached
to a [release](https://github.com/HardenSamba/Harden-Box-For-Samba-AD-idmap-sync/releases):

```sh
apt install ./samba-idmap-sync_0.2.0_all.deb
```

Without a release, build the package from a checkout on Debian stable:

```sh
apt install build-essential debhelper dh-python python3
dpkg-buildpackage -us -uc -b
apt install ../samba-idmap-sync_*_all.deb
```

The package creates the `samba-idmap-sync` account, its SSH home
`/var/lib/samba-idmap-sync-ssh` and this controller's key in
`/etc/hardensamba/samba-idmap-sync`, and leaves the units disabled. Then:

1. On every controller, add the public key of every other controller
   (`/etc/hardensamba/samba-idmap-sync/id_ed25519.pub`) to
   `/var/lib/samba-idmap-sync-ssh/.ssh/authorized_keys`, as
   `restrict,command="/usr/sbin/samba-idmap-sync relay" ssh-ed25519 AAAA... samba-idmap-sync@dc1`.
2. On every controller, record the ed25519 host key of every other controller
   in `/etc/hardensamba/samba-idmap-sync/known_hosts`, under its lowercase DNS
   host name, and only after checking its fingerprint. On the other
   controller, `dc2.example.com` here, print it:

   ```sh
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```

   Then on this controller, with the port sshd listens on (22 by default):

   ```sh
   ssh-keyscan -t ed25519 -p 22 dc2.example.com > /tmp/dc2.key
   ssh-keygen -lf /tmp/dc2.key
   cat /tmp/dc2.key >> /etc/hardensamba/samba-idmap-sync/known_hosts
   ```

   Append the line only if both fingerprints are the same. With a port other
   than 22, `ssh-keyscan` writes the name as `[dc2.example.com]:port`, which
   is what the client looks up. The client accepts only an ed25519 host key.
3. The other controllers are reached on the port the local sshd listens on. If
   theirs differs, set `ssh port` to it in
   `/etc/hardensamba/samba-idmap-sync/samba-idmap-sync.conf` on every controller.
4. Enable the units:
   `systemctl enable --now samba-idmap-sync samba-idmap-sync-serve.socket`.

`man samba-idmap-sync` has the details. A HardenBox image enables the units
during provisioning; the key exchange is still by hand in 0.2.0.

A system cloned from another one with the package installed has that system's
key. Give it its own before exchanging keys:

```sh
rm /etc/hardensamba/samba-idmap-sync/id_ed25519 /etc/hardensamba/samba-idmap-sync/id_ed25519.pub
dpkg-reconfigure samba-idmap-sync
```

## Related modules

- [samba-sysvol-pull](https://github.com/HardenSamba/Harden-Box-For-Samba-AD-Sysvol-Replication)
  copies SYSVOL to every Samba controller with its NT and POSIX permissions.
  It asks `samba-idmap-sync role` for the reference, runs
  `samba-idmap-sync sync` first, and copies with rsync, POSIX ACLs and
  extended attributes included, only from that reference.
- [tis-sysvolsync](https://github.com/tranquilit/tis-sysvolsync) is the
  Tranquil IT replicator, which runs `sysvolreset` after each change instead.

## Licence

Not chosen yet. The module imports Samba's Python bindings, which are licensed
GPL-3.0-or-later; see the open questions in the design.
