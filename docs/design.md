# samba-sync-idmap: design

Status: **draft, partly implemented.** Version 0.1.0 implements the pass of
5.3 from a snapshot file (steps 1 to 7), the export of 5.5 and the safety checks
of 5.9. The rest of the document is still design. The mechanism it rests on was checked on a running domain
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
as `samba-sysvol-replication` does with `rsync --acls --xattrs`, therefore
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

- Copying SYSVOL files. That is the replicator's job (`samba-sysvol-replication`
  or tis-sysvolsync); this module is what makes their POSIX ACLs meaningful.
- RFC 2307 attributes, and any change to the directory or its schema.
- Windows domain controllers, which do not use `idmap.ldb`.

## 5. Design

### 5.1 The reference

The reference is the controller that holds the PDC emulator role, discovered on
every run from the `fSMORoleOwner` of the domain object, never configured. GPMC
connects to that controller by default, so it is where policy permissions are
normally edited. A controller that finds it holds the role does not pull; it
only checks that its own allocation range is the reference range (5.2).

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

**Role transfer.** A controller that becomes PDC emulator holder still has its
provisional entries. Before acting as reference it renumbers each of them into
the reference range, above the highest reference xid it holds, and sets
`CN=CONFIG` back to the reference range. Until that has run, the others refuse
to pull from it (the reference must report the reference range in its
`CN=CONFIG`).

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
   recorded until every one is gone.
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

- **Pull over SSH (chosen).** On the reference, `samba-sync-idmap export`
  prints the snapshot (JSON lines) and is the only command the service account
  may run through sudo. The pulling controller verifies the reference's host
  key, as `samba-sysvol-replication` does, and applies the snapshot locally.
- **A snapshot file inside SYSVOL**, carried by the replicator. This needs no
  new channel, but nothing guarantees the snapshot arrives before the files
  whose ACLs depend on it, and the file would be readable by every
  authenticated user. Rejected for now.

### 5.6 Being called by the replicator

The order that matters is **mappings first, files second**. A replicator should
run the pass for a peer just before it copies files to that peer.
`samba-sync-idmap sync --reference <host>` is the entry point for that, so
`samba-sysvol-replication` can call it before each `rsync`. The service of 5.7
remains as a safety net for controllers that receive no files for a while.

### 5.7 The service

The synchronisation runs as a long-running systemd service,
`samba-sync-idmap.service`, on every domain controller, the PDC emulator holder
included. At the owner's request (2026-12-15) it starts automatically: it is
started with Samba, and stopped and restarted with it.

```ini
[Unit]
Description=Keep idmap.ldb aligned with the PDC emulator holder
After=samba-ad-dc.service network-online.target
Wants=network-online.target
PartOf=samba-ad-dc.service

[Service]
Type=notify
ExecStart=/usr/sbin/samba-sync-idmap run
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=60

[Install]
WantedBy=samba-ad-dc.service
```

What the service does:

- **One cycle, one child process.** Each cycle runs in a fresh process, which
  reads `smb.conf`, finds the PDC emulator holder and does the work. This
  follows contract 5.1, because `python3-samba` is not thread-safe. It also
  avoids a loadparm limit seen in the lab: a parametric option, once read,
  stays in the process even after it is removed from the file.
- **On the reference**, a cycle checks that `CN=CONFIG` holds the reference
  range. After a role transfer it renumbers the provisional entries first
  (5.2). Nothing is pulled.
- **On every other controller**, a cycle is the pass of 5.3.
- **Between cycles** the service sleeps for the interval of 5.8, read again at
  every cycle. A new value therefore applies from the next cycle, with no
  restart. `systemctl reload samba-sync-idmap` runs a cycle at once.
- **One pass at a time.** The service and the one-shot
  `samba-sync-idmap sync` that a replicator calls (5.6) take the same lock,
  `/run/samba-sync-idmap.lock`, so they never write `idmap.ldb` at the same
  time.
- **Health that means something** (contract 4.3). Every cycle reports its
  outcome as the unit's status line, through `sd_notify`, and in a state file
  under `/var/lib/samba-sync-idmap`. `samba-sync-idmap status` exits non-zero
  when the last successful pass is older than twice the interval. A failed
  cycle does not stop the service: an unreachable reference is a normal event,
  and the next cycle retries.

**Enabling.** Contract 4.2 says a unit must not be enabled by default on
install, so the package ships the service disabled. The owner decided on
2026-12-15 that the HardenBox provisioning enables it: `provision-samba-ad.sh`,
which both creates a forest and joins a controller, runs
`systemctl enable samba-sync-idmap.service` when the package is installed
(HardenSamba/Harden-Box-For-Samba-AD-ISO#18). On plain Debian, the
administrator enables it once with `systemctl enable --now samba-sync-idmap`.
Once enabled, the service starts with Samba at every boot.

### 5.8 Configuration

The interval is a parametric option of the `[global]` section of `smb.conf`,
in minutes. `testparm` accepts it without a warning:

```ini
[global]
    sync idmap:interval = 30
```

The module only reads `smb.conf`; contract 3.1 reserves writing it to the
component that owns it:

- **On a HardenBox image**, the `hb-sambaad` template sets the option, at its
  default of 30 (HardenSamba/Harden-Box-For-Samba-AD-ISO#18). That image's
  `smb.conf` includes no `conf.d` directory, which is why the option is in the
  template and not in a fragment.
- **On plain Debian**, the administrator adds the line. Without it the module
  uses 30 minutes.

Checked in the lab: Samba's `LoadParm` returns `'45'` for
`sync idmap:interval = 45` and `None` when the option is absent. The template of
#18 renders, `testparm` accepts the result and `LoadParm` reads `30`.

### 5.9 Safety

- `samba-sync-idmap verify` prints the divergence and changes nothing.
- Before its first write on a controller, the module keeps a copy of
  `idmap.ldb`, taken inside the pass's transaction so that it is exactly the state
  the pass starts from. The copy is made by a child process (`cp`): tdb holds the
  transaction's locks as POSIX locks of the process, and opening then closing the
  database file in the pass's own process would release them all. It is written
  under a temporary name, flushed to disk and renamed, so a failed copy is never
  taken for a backup.
- Every failure exits 2, so that 1 keeps meaning a divergence found by `verify`.
- A missing `idmap.ldb` is an error; the module never creates an empty one.
- An unreachable reference, a snapshot whose range does not match, or a
  reference still holding provisional entries ends the pass with no change and
  a non-zero exit status.
- Every change (SID, old xid, new xid) is written to the journal.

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
   `samba-sysvol-replication` does today. The repair of 5.4 is the building
   block both answers share.
2. **Files edited on a non-reference controller.** Their POSIX ACLs may carry
   provisional xids, which mean nothing on the reference when a bidirectional
   replicator carries them back. The repair of 5.4, run by the replicator on
   arrival, covers it; editing policies on the PDC emulator holder avoids it.
3. **The ranges.** Are 3000000–4000000 and 4000001–5000000 the right defaults,
   and should they be settable in `smb.conf`?
4. **Licence.** The module imports Samba's Python bindings, which are
   GPL-3.0-or-later. The licence of the module has to be chosen with that in
   mind.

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
  non-reference controller, followed by a `samba-sysvol-replication` pass and
  `samba-tool ntacl sysvolcheck` on both sides, needs a second controller.
- The repair on a real policy folder with a custom file ACL; the lab used a
  file outside SYSVOL.
