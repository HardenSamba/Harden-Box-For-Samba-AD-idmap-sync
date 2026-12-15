# samba-sync-idmap

> Keeps `idmap.ldb` on every Samba domain controller aligned with the PDC
> emulator holder, entry by entry and without restarting Samba.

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

**Design only. Nothing is implemented.** The mechanism it rests on was checked
on a running domain controller: an entry rewritten in `idmap.ldb` is used by
Samba without a restart once its cache keys are deleted, and re-applying a
file's stored NT descriptor recomputes its POSIX ACL. The design, those results
and what is still unchecked are in [docs/design.md](docs/design.md).

## How it is meant to work

- The controller that holds the PDC emulator role is the reference. It keeps the
  default identifier range, 3000000 to 4000000.
- Every other controller allocates its own identifiers in a separate
  provisional range, 4000001 to 5000000, so it never collides with the
  reference.
- A systemd service, `samba-sync-idmap.service`, runs on every domain
  controller and starts with Samba. Every 30 minutes by default, and just before
  a SYSVOL replication pass, each controller other than the reference pulls the
  reference's mappings over SSH. It applies the difference to its `idmap.ldb` in
  one transaction.
- The cache entries of the changed mappings are invalidated, and the SYSVOL
  files that carried an old identifier get their POSIX ACL recomputed from their
  stored NT descriptor.

The interval, in minutes, is a parametric option of the `[global]` section of
`smb.conf`, read again at every cycle. The module never writes `smb.conf`: on a
HardenBox image the `hb-sambaad` template sets it, and elsewhere the
administrator adds it.

```ini
[global]
    sync idmap:interval = 30
```

## Related modules

- [samba-sysvol-replication](https://github.com/HardenSamba/samba-sysvol-replication)
  copies SYSVOL between controllers with POSIX ACLs and extended attributes.
  It is the replicator this module is designed for first.
- [tis-sysvolsync](https://github.com/tranquilit/tis-sysvolsync) is the
  Tranquil IT replicator, which runs `sysvolreset` after each change instead.

## Licence

Not chosen yet. The module imports Samba's Python bindings, which are licensed
GPL-3.0-or-later; see the open questions in the design.
