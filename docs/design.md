# samba-idmap-sync: design

Status: **draft, partly implemented.** Version 0.1.0 implements the pass of
5.3 from a snapshot file (steps 1 to 7) and the safety checks of 5.9. Version 0.2.0 adds the service of 5.7, the role watch and role transfer
of 5.2 and the SSH transport of 5.5. Version 0.4.0 moves the configuration from
`smb.conf` to the module's own file (5.8) and makes `status` a verdict (5.7).
The repair of 5.4 is still design.
The module was called `samba-sync-idmap` until 2026-12-18. The mechanism it rests on was checked on a running domain
controller on 2026-12-14; section 8 gives the results. Every statement about Samba internals cites the source
file it was read from (Samba 4.25.3, the `v4.25.3-harden2` tree). A statement
that has not yet been checked on a running domain controller is marked
**hypothesis** and appears in the lab plan at the end.

## 1. The problem

Samba stores the Windows security descriptor of a SYSVOL file twice:

- as the NT descriptor itself, with SIDs, in the extended attribute
  `security.NTACL`;
- as the file's owner, group and POSIX ACL, with Unix identifiers (uid and gid,
  together called *xid* below), which the kernel enforces when smbd opens the
  file on behalf of a user.

On an Active Directory domain controller the translation between SID and xid
lives in `/var/lib/samba/private/idmap.ldb`, and every domain controller fills
its own copy independently. The same group can be 3000017 on one controller and
3000042 on another.

A SYSVOL replicator that carries POSIX ACLs and extended attributes as they are,
with `rsync --acls --xattrs` for example, therefore
writes the source controller's xids on the destination, where they mean
different principals. The NT descriptor arrives intact; the POSIX side is wrong.

## 2. Approaches considered

| Approach | Why it is not enough |
|---|---|
| `samba-tool ntacl sysvolreset` after every pass (tis-sysvolsync) | Rebuilds each policy folder from the `nTSecurityDescriptor` of its `groupPolicyContainer` (`python/samba/provision/__init__.py`, `set_gpos_acl`). Delegation set through GPMC survives; ACLs set only on files or sub-folders are lost on every pass. |
| Copy `idmap.ldb` from the PDC emulator holder | Replaces the whole file, so `samba-ad-dc` must be stopped and restarted on every copy, and the local mappings of the destination are thrown away. |
| RFC 2307 attributes (`idmap_ldb:use rfc2307 = yes`) | Needs a `uidNumber` or `gidNumber` managed for every principal. Well-known SIDs (Administrators, Authenticated Users, SYSTEM, CREATOR OWNER) carry no such attribute and still come from `idmap.ldb`. |

This module takes the second approach and removes its cost: it **updates the
entries** of `idmap.ldb` from the reference instead of replacing the file, so
that no restart is needed.

## 3. What idmap.ldb contains

Read from `source4/winbind/idmap.c`, `python/samba/idmap.py` and
`source4/setup/idmap_init.ldif`:

- **`CN=CONFIG`** holds the allocation state: `lowerBound` (3000000 at
  provisioning), `upperBound` (4000000, inclusive) and `xidNumber`, the next
  free xid (the high-water mark).
- **`CN=<SID>`**, object class `sidMap`, holds one mapping: `objectSid`,
  `xidNumber` and `type` (`ID_TYPE_UID`, `ID_TYPE_GID` or `ID_TYPE_BOTH`).
  Allocated entries are `ID_TYPE_BOTH`.
- **Fixed mappings** written at provisioning by `setup_name_mappings`
  (`python/samba/provision/__init__.py`): `S-1-5-7` to the local `nobody`
  uid, `<domain SID>-500` to uid 0 and `<domain SID>-513` to the local
  `users` gid. These resolve to accounts of the host through NSS, sit below
  `lowerBound`, and may legitimately differ from one controller to another.

**Allocation is local and continuous.** When a SID has no mapping, the
controller takes `xidNumber` from `CN=CONFIG`, increments it and writes the new
`sidMap` entry, all inside an ldb transaction that repeats the lookup first
(`idmap_sid_to_xid`, around `source4/winbind/idmap.c:548-620`). This happens
whenever an unmapped SID appears in a token: every logon, and every client that
reads its policies from that controller. It is not limited to SIDs that appear
in a SYSVOL ACL.

**Mappings are cached** in `gencache.tdb` under the keys
`IDMAP/SID2XID/<sid>`, `IDMAP/UID2SID/<uid>` and `IDMAP/GID2SID/<gid>`
(`source3/lib/idmap_cache.c`). `net cache del <key>` removes one key and
`net cache flush` removes them all.

**RFC 2307 comes first when it is enabled.** With `idmap_ldb:use rfc2307 = yes`,
a user or group whose directory object carries `uidNumber` or `gidNumber` is
mapped from those attributes before `idmap.ldb` is consulted
(`source4/winbind/idmap.c`, around line 448). The owner decided on 2026-12-15
that HardenBox controllers do not set that option: `idmap.ldb`, kept aligned by
this module, is the only source of Unix identifiers there
(HardenSamba/Harden-Box-For-Samba-AD-ISO#18 removes it from the `smb.conf`
template). On another deployment that does set it, the module still works: it
covers every SID without those attributes, the well-known SIDs included, and the
`uidNumber` and `gidNumber` values must stay out of both ranges of 5.2.

## 4. Goals and non-goals

Goals:

- Every domain controller maps every SID the reference knows to the same xid
  as the reference.
- No restart of `samba-ad-dc`.
- Interval configurable in Samba configuration, 30 minutes by default.
- SYSVOL files whose POSIX side referenced a mapping that changed are repaired
  without losing their NT descriptor.
- A verification mode that reports divergence and changes nothing.

Non-goals:

- Copying SYSVOL files. That is the replicator's job (`samba-sysvol-pull`
  or tis-sysvolsync); this module is what makes their POSIX ACLs meaningful.
- RFC 2307 attributes, and any change to the directory or its schema.
- Windows domain controllers, which do not use `idmap.ldb`.

## 5. Design

### 5.1 The reference

By default the reference is the controller that holds the PDC emulator role,
read from the `fSMORoleOwner` of the domain object in the local directory. GPMC
connects to that controller by default, so it is where policy permissions are
normally edited.

A Windows controller has no `idmap.ldb`, so a Windows holder cannot be the
reference. Two options of the configuration file (5.8) name another one (owner's
decision, 2026-12-19):

| `reference priority` | PDC emulator holder | `reference` | Reference |
|---|---|---|---|
| `pdc` (default) | Samba | any | the holder; the option is not used |
| `pdc` | Windows | absent | none: the role reading fails |
| `pdc` | Windows | a Samba controller | the named controller |
| `reference` | any | a Samba controller | the named controller |
| `reference` | any | absent | the holder, and a configuration problem is reported |

The named controller is checked at every role reading: its DNS name must be the
`dNSHostName` of a server object whose NTDS Settings object holds this domain
(`msDS-hasMasterNCs`, `hasMasterNCs` or `msDS-hasDomainNCs`; the configuration
partition also lists the other domains' controllers), and the `operatingSystem`
of its computer object must not start with `Windows`. Samba writes
`Samba-<version>` there at provisioning and may leave it unset on a joined
controller; Windows always sets it. A name that is unknown or names a Windows
controller fails the reading when the name is used, as does a Windows holder
with no controller named; when the holder wins, the same mistake is reported as
a configuration problem, before the day the name is needed. The failure goes to the journal once,
and again when its reason changes, to the unit's status line, and to `status`
after three role checks; nothing runs until the reading succeeds again, and the
service keeps reading.

The role version (5.7) of a named reference is derived from its name, above any
version of `fSMORoleOwner`: it changes when the name does, and not when the PDC
emulator role moves between Windows controllers. A named reference has no
originator: the handover comes from the last other reference seen, and so does a
handover across a change of source (named to holder or back), since the
originator of the last `fSMORoleOwner` change may be months old. A Windows
originator of a role change is never taken for a previous reference. When the
reference stays the same controller but its source changes (the role comes back
to the named Samba controller, or the priority is changed), the version changes
and the controller, once promoted at the previous version, promotes again as an
adoption: it keeps its database, with no handover. A promotion still waiting
for its handover keeps waiting for it.

Every controller reads its own configuration file, so the two options must be the
same on every controller. Two kinds of disagreement are caught:

- a follower that names a controller which does not take itself for the
  reference is refused a reference snapshot, and says so;
- when a named reference is involved before or after the change, a promotion
  whose handover comes back as a reference snapshot, not a handover one, means
  the previous reference still takes itself for the reference: the promotion
  fails, and is not given up by the handover window (5.2), until the options
  agree and the previous reference has read them, or until `skip-handover`.
  Within the PDC emulator role the same snapshot is accepted (5.2). A named reference also asks the Samba PDC emulator holder at
  each check, and fails when it serves a reference snapshot; a holder that
  cannot be reached proves nothing.

The version of a named reference is the same each time that controller is
named, and going back to the holder brings back the role's version. A controller
whose service was stopped through a change of reference, and back, therefore
sees no change when it starts: it resumes as it was, without a handover from the
reference of the meantime, whose allocations can then be given again. Change
the two options only while the service runs on every controller, and wait for
every controller to follow (`status`) before changing them again.

Every controller runs the same service, `samba-idmap-sync` (5.7). It reads the
role every 30 seconds and behaves according to it: the holder keeps its database
in the reference layout and answers export requests; every other controller
pulls from the holder. A role transfer is therefore noticed within 30 seconds on
the controllers that see it, and the service changes behaviour on its own (5.2).

### 5.2 Two disjoint ranges

Pulling the reference's entries is not enough on its own: the destination keeps
allocating from its own counter, in the same range as the reference, and the
next pull collides (same xid, different SID). The module therefore splits the
id space in two:

| Range | Default | Used by |
|---|---|---|
| Reference range | 3000000 – 4000000 (the provisioning default) | The PDC emulator holder. Entries in this range are the ones pulled. |
| Provisional range | 4000001 – 5000000 | Every other controller, for SIDs the reference has not mapped yet. |

On every other controller the module sets `CN=CONFIG` to the provisional range.
Its own allocations then never collide with the reference's. A provisional entry
is temporary: once the reference maps the same SID, the next pull replaces it.
Provisional entries are never copied anywhere, so two non-reference controllers
may give the same provisional xid to different SIDs without consequence.

**Role transfer.** Each controller reads, every 30 seconds, the `fSMORoleOwner`
of the domain object in its own directory, and the replication metadata of that
attribute: its version, and the invocation ID of the controller that made the
last change. A change of version is a role change, even when the value reads the
same as at the last check, so a role that went A to B and back to A between two
checks is still seen. In a transfer the old holder writes the new owner itself
(`getncchanges_change_master`, `source4/rpc_server/drsuapi/getncchanges.c`), so
the originator of the change is the previous holder. In a seizure the new holder
writes it, so the originator is the local controller; the previous holder is then
the last other holder this controller recorded.

The service acts on what it reads:

- **Promotion**, on a controller that reads itself as holder at a version it has
  not promoted at. In one transaction:
  1. *Handover.* The previous holder's reference-range entries are pulled and
     merged as in a pass (5.3, steps 3 and 4). This picks up what the previous
     holder allocated since this controller's last pull. While the reference
     comes from the PDC emulator role before and after the change, any snapshot
     the previous holder serves is accepted, `reference` or `handover` (5.5): a
     previous holder that has not noticed the change yet, such as one whose
     directory a seizure has not reached, still answers `reference`, with the
     same content. When a named reference is involved, a `reference` answer is
     refused instead (5.1). When the handover itself fails, it is
     retried at every role check; once 2 minutes have passed since the change
     was first seen, the promotion goes ahead without it, and the service reports
     a warning naming the previous holder and the reason. A promotion that fails
     for another reason, such as a full disk, keeps asking for the handover. `samba-idmap-sync
     skip-handover`, followed by `systemctl reload samba-idmap-sync`, ends the
     wait at once, for a seizure from a holder that is up but must not be
     trusted. The request lasts only while a promotion is pending: the service
     drops it at any role check that calls for something else.
  2. *Gap.* Identifiers above the highest reference xid now known are left
     unused: 1000 after a handover, 100000 without one. The base includes the
     local reference-range entries, the handover's, and the high-water mark of
     `CN=CONFIG` when it holds the reference range, so a promotion never lowers
     it. Followers may hold
     entries the previous holder allocated after this controller's last pull,
     up to one interval of them when the handover is skipped; the gap keeps the
     new holder's allocations from landing on them.
  3. *Renumbering.* Each provisional entry is given the next xid above the gap,
     in the order it was allocated, and its old xid is recorded for the cache
     and SYSVOL.
  4. `CN=CONFIG` is set to the reference range, its high-water mark above the
     renumbered entries. A promotion that would go past the top of the reference
     range writes nothing and fails.
  The version promoted at is recorded in the state directory right after the
  commit, and in the state file (5.7). A promotion at a version already recorded,
  on a database in the reference layout, writes nothing: a promotion killed after
  its commit, before the service saw it succeed, is not repeated with a second
  gap. Until the promotion is recorded, the controller serves only `handover`
  snapshots, so followers cannot pull a half-promoted database.
- **Already promoted.** A controller that reads itself as holder at the version
  recorded in its state file does nothing more: restarting Samba, and therefore
  the service, never promotes again. On the very first start, with no state file,
  a holder whose `CN=CONFIG` already holds the reference range and which has no
  provisional entry adopts its database: nothing was ever synchronised before, so
  no entry is merged or renumbered. If the previous holder serves a handover
  whose identifiers reach the high-water mark, the mark is raised 1000 above
  them, so that the new holder never gives out an identifier the previous one
  already gave.
- **Demotion**, on a controller that held the role and no longer does.
  `CN=CONFIG` is moved to the provisional range at once, in its own transaction,
  so the controller stops allocating reference xids within 30 seconds. Its
  reference-range entries stay; it serves them as a `handover` snapshot, and its
  next pass aligns it with the new holder.
- **Followers** that only see the holder change pull from the new holder at once.
  Until the new holder has promoted, it serves only `handover` snapshots, which a
  pass refuses, and the pass is retried at every role check (5.7).

Entries a previous holder allocated in its last seconds as holder, and that the
new holder never saw, are not lost: they are local reference-range entries the
new holder does not know, which a follower keeps until the new holder gives the
same xid to another SID. The pass then evicts them (5.3, step 3) and Samba maps
the SID again, in the provisional range, at its next use.

### 5.3 One synchronisation pass

On each controller that is not the reference:

1. Read the reference snapshot: every `sidMap` entry whose xid lies in the
   reference range, with its type (5.5).
2. Open the local `idmap.ldb`, start a transaction, and only then read the local
   entries and `CN=CONFIG`. Reading first and writing later would let Samba
   allocate in between: its allocator hands out `CN=CONFIG`'s next xid without
   checking whether another entry holds it, and ldb does not make `xidNumber`
   unique, so a stale plan can leave two SIDs on one xid.
3. For each reference entry:
   - same SID, same xid and type locally: nothing to do;
   - same SID with another xid or type: modify it, and record the old xid;
   - the xid is held locally by another SID: delete that local entry (it is
     provisional by construction, or a pre-migration divergence), and record it.
4. Leave untouched every local entry outside the reference range that does not
   conflict, and the fixed provisioning mappings in every case: `S-1-5-7` and the
   domain's `-500` and `-513`, when they map outside both ranges. Any other entry
   outside both ranges is aligned like the rest.
5. Make sure `CN=CONFIG` holds the provisional range and a high-water mark
   inside it.
6. Record the cache keys of step 7 in the state directory, then commit. The whole
   pass is one transaction: either the database matches the snapshot or it is
   unchanged.
7. Invalidate, with `net cache del`, the cache keys of every changed SID and of
   both its old and its new xid, as uid and as gid (`IDMAP/SID2XID/<sid>`,
   `IDMAP/UID2SID/<xid>`, `IDMAP/GID2SID/<xid>`), instead of flushing the whole
   cache. The new xid matters too: a reverse lookup of an xid nobody owns
   caches the fallback SID `S-1-22-1-<xid>` or `S-1-22-2-<xid>` for the full
   cache lifetime, seven days by default (observed in the lab, section 8). `net`
   answers the same failure for a key that is not cached and for one it could not
   delete, so a key it fails on is looked up again with `net cache get`, and kept
   when still there. It also fails the same way when it cannot open
   `gencache.tdb` for writing, so a pass refuses to write anything unless the
   cache is writable. The recorded keys are deleted first by the next run, before
   it reads a snapshot, when a pass is interrupted after its commit, and they stay
   recorded until every one is gone. They are deleted 200 at a time, and the keys
   left are recorded after each batch, so an interrupted deletion resumes where
   it stopped.
8. Repair SYSVOL (5.4) for the recorded changes.

Entries that disappear from the reference are not deleted locally. Deletion
does not happen in normal operation, and keeping a stale mapping is harmless.

Concurrency with Samba is the transaction's job: Samba's own allocation repeats
its lookup inside its transaction (`source4/winbind/idmap.c:554`), so it cannot
use a mapping the pass has just removed.

### 5.4 Repairing SYSVOL after a change

A changed mapping leaves stale files behind: those whose owner, group or POSIX
ACL still carries the old xid. The repair does **not** run `sysvolreset`.
For each such file it reads the descriptor stored in `security.NTACL` and writes
it back through Samba's VFS layer (`samba.ntacls.setntacl`, the call
`sysvolreset` itself uses). That recomputes the owner, the group and the POSIX
ACL from the SIDs with the local mappings and keeps every custom permission.

The files are found by scanning SYSVOL for owners, groups and ACL entries in the
set of old xids. Allocated entries are `ID_TYPE_BOTH`, so one SID appears in a
POSIX ACL twice, as a `user:` entry and as a `group:` entry, and both must be
matched. Afterwards `samba-tool ntacl sysvolcheck` must pass.

### 5.5 Transport

`idmap.ldb` is not reachable over LDAP, and reading it needs root. Two
transports were considered:

- **Pull over SSH to a local socket (chosen).** The puller runs `ssh` as root
  with the module's key, to the `samba-idmap-sync` account of the other
  controller. That account can run one command and nothing else: its
  `authorized_keys` line forces `/usr/sbin/samba-idmap-sync relay`, with
  `restrict`. `relay` runs unprivileged: it connects to the Unix socket
  `/run/samba-idmap-sync/serve.sock` and copies what it receives to standard
  output. That socket belongs to the socket unit
  `samba-idmap-sync-serve.socket` (`SocketMode=0660`, group
  `samba-idmap-sync`, `Accept=yes`), which starts one
  `samba-idmap-sync-serve@.service` instance per connection, unloaded when it
  ends, failed or not (`CollectMode=inactive-or-failed`). That instance runs
  `samba-idmap-sync serve` as root, with the connection as standard output, and
  prints the snapshot (JSON lines).
- **sudo**. Rejected: on a HardenBox image
  `secop-harden` makes `/usr/bin/sudo` mode 4750, owned by `root:sudo`, and the
  account is not in group `sudo`, so it cannot even execute it.
- **A snapshot file inside SYSVOL**, carried by the replicator. This needs no
  new channel, but nothing guarantees the snapshot arrives before the files
  whose ACLs depend on it, and the file would be readable by every
  authenticated user. Rejected.

The socket unit does not depend on Samba, so a controller whose Samba is stopped
still serves a handover. What `serve` prints depends on the serving
controller's state, and says which in the snapshot header:

| Serving controller | Header `source` | Content |
|---|---|---|
| Reads itself as holder, promotion committed at the current version | `reference` | Every reference-range entry. |
| Anything else | `handover` | Every reference-range entry it holds, whatever its `CN=CONFIG`. |

A pass accepts only a `reference` snapshot. A promotion accepts either.

**The account** is a system account, created by the package through
`sysusers.d`, with shell `/bin/sh`, since sshd runs a
forced command through the login shell, and a home of its own,
`/var/lib/samba-idmap-sync-ssh`. The home, its `.ssh` and `authorized_keys` are
owned by root, modes 0755, 0755 and 0644, which `StrictModes` accepts: the
account cannot rewrite its own forced-command line. The package declares them in
`tmpfiles.d`, so they are created at installation and their owner and modes are
restored at every boot. The state directory stays root's, mode 0700.

**The package** (`samba-idmap-sync`, Debian stable) installs the command in
`/usr/sbin`, the Python package, the three units, installed disabled, and a man
page. At installation it creates this controller's key,
`/etc/hardensamba/samba-idmap-sync/id_ed25519`, and an empty `known_hosts`; a
reinstallation or an upgrade keeps both. An upgrade stops the service and the
socket before it replaces the code, since the service starts its children from
that code, then reloads systemd and starts again those that were running.
Removal stops both. A system cloned with the package installed shares the
original's key: removing the key and running `dpkg-reconfigure
samba-idmap-sync` creates its own. A purge removes the key,
`known_hosts` and the SSH home, which hold only trust between controllers, and
keeps the state directory, which holds the copy of `idmap.ldb` taken before the
first write, and the account, as Debian keeps system accounts.

**The client** runs `/usr/bin/ssh -F /dev/null` with `BatchMode=yes`,
`StrictHostKeyChecking=yes`, `HostKeyAlgorithms=ssh-ed25519`, `UserKnownHostsFile` set to
`/etc/hardensamba/samba-idmap-sync/known_hosts`, `GlobalKnownHostsFile=/dev/null`,
`IdentitiesOnly=yes`, `ConnectTimeout=15`, `ServerAliveInterval=15`,
`ServerAliveCountMax=4`, the key `/etc/hardensamba/samba-idmap-sync/id_ed25519`
and the port `ssh port` (5.8). `-F /dev/null` keeps root's own ssh
configuration out of it. The other controller's address is the lowercase
`dNSHostName` of its server object, read from the directory, and its ed25519
host key must be recorded under that name (as `[name]:port` when the port is
not 22). Only that key type is accepted, so a key of another type recorded
without checking cannot authenticate a peer. `ssh-keyscan -t ed25519 -p port`
writes the line in that form; its fingerprint is compared with the one the
other controller prints before it is recorded.

**Distribution.** Every controller can become the holder, and any controller can
be a previous holder, so every controller's public key goes into every other
controller's `authorized_keys`, and every host key into every `known_hosts`.
Recording a host key confirms an expected fingerprint; it never accepts whatever
answers. A later version adds `samba-idmap-sync trust <dc> --expect SHA256:...`,
and a check that every controller listed in
the directory can be reached, so that missing trust is seen before a role
transfer needs it. When a controller is demoted, its key is removed from every
other controller.

### 5.6 Being called by the replicator

The order that matters is **mappings first, files second**. `samba-idmap-sync
sync` runs one pass at once, from the holder named in the local directory; it
takes no host argument, so a caller cannot point it at a controller that is not
the holder. It has to run on the controller that receives files.
`samba-sysvol-pull` runs on the controller that receives files and calls it
before each `rsync`. A replicator that drives every transfer from the source
instead needs a channel to the peer that this module does not provide; that is
the replicator's change to make. Without it, a file can arrive before its mappings for at most one
interval, and the repair of 5.4 covers it.

### 5.7 The service

The service is `samba-idmap-sync.service`, installed by the `samba-idmap-sync`
package on every domain controller with the serving units of 5.5. At the owner's request (2026-12-15) it starts
automatically: it is started with Samba, and stopped and restarted with it.

```ini
[Unit]
Description=Keep idmap.ldb aligned with the PDC emulator holder
After=samba-ad-dc.service network-online.target
Wants=network-online.target
PartOf=samba-ad-dc.service

[Service]
Type=notify
ExecStart=/usr/sbin/samba-idmap-sync run
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=60

[Install]
WantedBy=samba-ad-dc.service
```

**The loop.** The long-running process never imports `python3-samba`. Every 30
seconds by default (`role check`, 5.8) it starts a child process,
`samba-idmap-sync role`, which reads the configuration file and the local directory and
prints one JSON line: whether this controller holds the role, the holder's host
name, the version and the originator of the last role change, this controller's
identity, and the configuration. Work then runs in other child processes, each
one command of the same program. This follows contract 5.1, because
`python3-samba` is not thread-safe, and avoids a loadparm limit seen in the lab:
a parametric option, once read, stays in the process even after it is removed
from the file. Each child is killed if it runs longer than its time limit.

The loop decides from the role it reads and from its state file,
`/var/lib/samba-idmap-sync/state.json`, which it reads at start and rewrites,
durably, after every role check and every command. Due times are computed from
the time of the last attempt and the interval in force now, so a new interval
applies at the next role check:

| Role read | State | What runs |
|---|---|---|
| Holder | promoted at this version | An interval after the last check or promotion, `check`: `CN=CONFIG` holds the reference range and no provisional entry exists. A failure is reported, not repaired silently. |
| Holder | anything else | `promote`, with the previous holder for the handover (5.2), retried at every role check until it succeeds. |
| Not holder | mode `reference`, or no mode | `demote`, then a pass at once. |
| Not holder | mode `follower` | A pass (`pull`) when one is due: an interval after the last attempt, at once when the holder or the role version changed, and at every role check while the last pass failed within 10 minutes of a role change or of the service start. |
| Cannot be read | anything | Nothing. Reported; the state is kept. |

The state file records this controller's identity: the domain SID and the
`objectGUID` of its NTDS Settings object. A state file of another identity, left
by a controller that was demoted and joined again, is set aside and a new one is
started; the first backup of 5.9 is named after the identity for the same
reason.

`pull`, `sync`, `promote` and `demote` take the same lock,
`/run/samba-idmap-sync.lock`, so they never write `idmap.ldb` at the same time.

The loop waits on a selector over a pipe registered with `signal.set_wakeup_fd`,
with the next deadline as timeout, and reads a child's output through the same
selector. `systemctl reload samba-idmap-sync` (SIGHUP) runs a role check at once
and makes a pass due; received while a child runs, it takes effect when the child
ends. SIGTERM kills a running child, whose uncommitted transaction tdb discards,
and stops the loop.

**Health that means something** (contract 4.3). Every role check and every
command updates the state file (mode, holder, the last success and the last
failure of each step, with the reason) and the unit's status line through
`sd_notify`. The unit is reported ready after the first role check, whatever it
found, before any command runs: a first pass of many changes can take longer
than systemd's start timeout. A problem of the configuration file (5.8), such as
a value that falls back to its default, is written to the journal when it
appears or changes, and kept in the state.

**`samba-idmap-sync status`** answers one question, whether the
synchronisation works, from the state file (owner's decision, 2026-12-21: the
detail only when it fails). The synchronisation fails when:

- the last successful role check is older than three role-check periods;
- as a follower, no pass has succeeded for twice the interval, or, after the
  service start or a role change, for 10 minutes;
- as holder, `check` failed or has not succeeded for twice the interval, since
  the last promotion;
- the role reads holder but the promotion has not succeeded within 10 minutes.

When it works, `status` prints one line and exits 0:

```text
OK: last pass at 2026-12-21 10:02:13, from dc1.example.com
OK: this controller is the reference; last check at 2026-12-21 10:02:13
```

Within the first 10 minutes after the service start or a role change, before the
first pass or the promotion, it prints `WAITING:` and what it waits for, followed
by the last attempt's failure if there is one, and still exits 0: a failure there
is not yet one of the cases above. A controller that has not left the reference
role yet waits for, and fails on, its `demote`, not a pass. A start makes a pass,
or on the holder a check, due at once, so that a restart between two passes, an
upgrade for instance, does not leave a working follower waiting a whole
interval.

When it fails, it exits 1 and prints since when, the number of errors and each
one, as the step and the reason of its last failure:

```text
FAILING since 2026-12-21 09:40:02
errors: 2
  role: cannot open sam.ldb
  pull from dc1.example.com: cannot fetch the snapshot from dc1.example.com: Permission denied (publickey).
```

"Since" is the oldest of the errors' last successes, or the service start or
role change they should have followed. A failure already fixed by a later
success is not shown, nor one older than the start or role change a step waits
on; the unit's status line follows the same rule. A step that
is overdue with no failure recorded says that no attempt ran; for the role, that
the service may not be running. The problems of the configuration file and a
promotion made without its handover follow as `warning:` lines, which never fail
`status`. The whole state stays in `/var/lib/samba-idmap-sync/state.json`, and
every attempt in the journal.

It exits 2, with the reason on standard error and no verdict, when the state
file is missing, because the service never ran on the controller, or cannot be
read, for instance when `status` is run without root: an empty state would read
as a service that has not started.

A failed command does not stop the service: an unreachable holder
is a normal event, and the next attempt retries.

**Enabling.** Contract 4.2 says a unit must not be enabled by default on
install, so the package ships the service disabled. The owner decided on
2026-12-15 that the HardenBox provisioning enables it: `provision-samba-ad.sh`,
which both creates a forest and joins a controller, enables the unit when the
package is installed (HardenSamba/Harden-Box-For-Samba-AD-ISO#18, to be renamed
to `samba-idmap-sync.service`), and enables `samba-idmap-sync-serve.socket` with
it. On plain Debian, the administrator enables both
once with `systemctl enable --now samba-idmap-sync samba-idmap-sync-serve.socket`. Once enabled, the service
starts with Samba at every boot.

### 5.8 Configuration

The module has its own configuration file,
`/etc/hardensamba/samba-idmap-sync/samba-idmap-sync.conf`, in the directory
contract 3.3 gives it (owner's decision, 2026-12-21: no link with Samba's
`smb.conf` any more). The package ships it with every default, as a conffile
(contract 3.4): an administrator's changes survive upgrades, and dpkg asks before
replacing a changed file. Samba never reads it, and the module no longer reads
or writes `smb.conf` for its settings; it still uses Samba's own `smb.conf`,
through `LoadParm`, to find Samba's databases. `--config` names another file.

```ini
interval = 30
role check = 30
ssh port =
reference =
reference priority = pdc
```

| Option | Unit | Default | Meaning |
|---|---|---|---|
| `interval` | minutes, at most 10080 | 30 | Time between two passes on a follower, and between two checks on the holder. |
| `role check` | seconds, at most 86400 | 30 | Time between two readings of the role. |
| `ssh port` | | the local sshd's | The port of the other controllers' sshd. Every controller uses the same. Unset, it is the port the local sshd listens on, read with `sshd -T` at each connection, or 22 when that fails, as 0.3.0's `configure` did once on installation. |
| `reference` | | none | The DNS name of a Samba controller to take as reference (5.1). |
| `reference priority` | | `pdc` | `pdc`: the PDC emulator holder, when it runs Samba; `reference`: the named controller (5.1). |

One option per line, `option = value`. A line that starts with `#` or `;` is a
comment; a comment after a value is not one, and makes the value wrong. Option
names are read in any case and with any spacing (`Role  Check`); an empty value
is the default. A line that is not `option = value`, an unknown option (the old
`idmap sync:` names included) and an option set twice are reported with their
line number, and the last value set is used. A value that is not a positive
integer, a number above its bound, or a priority other than `pdc` and
`reference`, is reported and the default is used. A missing or unreadable file
gives the defaults, and says so; a byte that is not UTF-8 only spoils its own
line, and a byte order mark is ignored. These problems never stop the service: they go to the
journal and to `status` as warnings (5.7).

The file is read again at every role check, so a change applies within one role
check, with no restart of the module.

**From 0.3 and earlier.** Those versions read parametric options `idmap sync:*`
in the `[global]` section of `smb.conf`, and 0.3.0 added them there on
installation (an exception to contract 3.1, now unused). Nothing is carried over
(owner's decision, 2026-12-21): the new file starts from the defaults, and the
old lines are no longer read. On an upgrade from an earlier version, `postinst`
lists the `idmap sync:` lines it finds in `/etc/samba/smb.conf`, which it reads
but never changes, and asks the administrator to set the values to keep in the
new file, without the prefix, and then to delete those lines, except
`idmap sync:ssh port`, which `samba-sysvol-pull` 0.1 still takes as its own
default port, unless `sysvol pull:ssh port` is set. Until `reference` is set
again, a controller that named a reference because the PDC emulator holder runs
Windows fails its role readings, and with `reference priority = reference` and
a Samba holder the reference moves back to the holder: the named controller
demotes and the holder promotes, and the reverse happens once both options are
set again on every controller. Set them right after each upgrade. The
`smb.conf.before-configure` copies 0.3.0 kept in `/var/lib/samba-idmap-sync`
are left there. A HardenBox image that passes a non-default sshd port must
write it to the new file, or leave `ssh port` unset so that the local sshd's is
used.

### 5.9 Safety

- `samba-idmap-sync verify` prints the divergence and changes nothing.
- Before its first write on a controller, the module keeps a copy of
  `idmap.ldb`, taken inside the pass's transaction so that it is exactly the state
  the pass starts from. Its name carries the controller's identity (5.7). The copy is made by a child process (`cp`): tdb holds the
  transaction's locks as POSIX locks of the process, and opening then closing the
  database file in the pass's own process would release them all. It is written
  under a temporary name, flushed to disk and renamed, so a failed copy is never
  taken for a backup.
- Every failure exits 2, so that 1 keeps meaning a divergence found by `verify`.
- A missing `idmap.ldb` is an error; the module never creates an empty one.
- An unreachable holder, a snapshot whose range does not match, or a `handover`
  snapshot ends the pass with no change and a non-zero exit status.
- Every change (SID, old xid, new xid) is written to the journal as soon as it
  is committed, before the cache entries are deleted.

## 6. First run on an existing domain

On a domain that has been running for a while, every non-reference controller
already holds many entries in the reference range that disagree with the
reference. The first pass is therefore the big one:

1. `verify` on each controller, read by the administrator.
2. A backup of `idmap.ldb`.
3. The pass, which moves `CN=CONFIG` to the provisional range and rewrites the
   divergent entries.
4. A full repair of SYSVOL rather than a targeted one, then `sysvolcheck`.

## 7. Open questions

1. **Should the replicator regenerate POSIX ACLs instead?** If the replicator
   carried only `security.NTACL` and re-applied it on arrival with
   `setntacl` (5.4), every controller would derive its POSIX ACLs from its own
   mappings and `idmap.ldb` would no longer need to agree at all. This is closer
   to what DFS-R does, since DFS-R carries the NT descriptor. This module is
   needed as long as the replicator copies POSIX ACLs as they are, which
   `samba-sysvol-pull` does today with rsync. The repair of 5.4 is the building
   block both answers share.
2. **Files edited on a non-reference controller.** Their POSIX ACLs may carry
   provisional xids, which mean nothing on the reference when a bidirectional
   replicator carries them back. The repair of 5.4, run by the replicator on
   arrival, covers it; editing policies on the PDC emulator holder avoids it.
3. **The ranges.** Are 3000000–4000000 and 4000001–5000000 the right defaults,
   and should they be settable in the configuration file?
4. **Licence.** The module imports Samba's Python bindings, which are
   GPL-3.0-or-later. The licence of the module has to be chosen with that in
   mind; until then the package's `debian/copyright` reserves all rights.
5. **Unit hardening.** The units set no systemd sandboxing. The service writes
   `idmap.ldb`, Samba's cache and its state, and runs `ssh` and `net`; a
   sandbox listing exactly those paths should be tried on a lab controller.

## 8. Lab results (env200, 2026-12-14)

Run on env200-dc1, Samba `4.25.3+dfsg-1~bpo13+1+harden2`, which holds the PDC
emulator role, with `samba-ad-dc` running throughout. The test created a group
under `OU=SambaAD-Test`, a file under `/var/tmp`, and removed both afterwards,
with the group's `idmap.ldb` entry and cache keys. No other mapping and not
`CN=CONFIG` were written.

| # | Check | Result |
|---|---|---|
| 1 | A change written into `idmap.ldb` by another process, `ldbmodify` in its own transaction, is used by the running winbindd without a restart | **Confirmed.** The group's xid moved from 3000182 to 4000001. `samba-ad-dc` kept MainPID 893 and winbindd kept PID 940 from start to end. |
| 2 | The cache hides the change until the keys are deleted | **Confirmed.** Before `net cache del`, `wbinfo --sid-to-gid` still gave 3000182. After deleting only that SID's and those two xids' keys, `wbinfo --sid-to-gid`, `wbinfo --gid-to-sid` and `getent group` all gave 4000001, and 3000182 resolved to the fallback `S-1-22-2-3000182`. |
| 3 | A reverse lookup of an unowned xid is cached | **Confirmed, and it matters.** Probing 4000001 before the change cached `S-1-22-2-4000001` and `S-1-22-1-4000001` for seven days. Section 5.3 step 7 deletes the new xid's keys for that reason. |
| 4 | Re-applying the stored NT descriptor recomputes the POSIX ACL | **Confirmed.** `samba-tool ntacl set "$(samba-tool ntacl get --as-sddl f)" f` replaced `user:3000182` and `group:3000182` by `user:4000001` and `group:4000001`; the NT descriptor read back was identical. |
| 5 | The interval option is readable through `LoadParm` | **Confirmed**, with the caveat of 5.7. |

Not checked yet:

- **Sessions already open on smbd.** A user's token, with the xids of its
  groups, is built at session setup, so an open session presumably keeps the
  old xids until the client reconnects. How long that lasts and whether it
  matters for SYSVOL reads is still to be measured.
- The test ran on the reference controller itself. A full pass on a
  non-reference controller, followed by a `samba-sysvol-pull` pass and
  `samba-tool ntacl sysvolcheck` on both sides, needs a second controller.
- The repair on a real policy folder with a custom file ACL; the lab used a
  file outside SYSVOL.
