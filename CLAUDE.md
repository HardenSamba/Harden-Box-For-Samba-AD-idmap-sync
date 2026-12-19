# samba-idmap-sync: project instructions

## 1. What this repository is

Keeps `idmap.ldb` on every Samba domain controller aligned with the PDC emulator
holder, entry by entry and without restarting Samba, so that SYSVOL POSIX ACLs
copied between controllers mean the same principals everywhere.

It is one module of the HardenSamba ecosystem. It installs and runs on a plain
Debian system; it must never require the HardenSamba image.

## 2. Read first

1. The [module contract](https://github.com/HardenSamba/Harden-Box-For-Samba-AD-Sysvol-Replication/blob/38518f4332f589700ff21bf0a2b7d97b769e7557/CONTRACT.md)
   is normative. Everything below only restates parts of it.
2. `MODULE.yaml` declares what this module needs and what it touches. Anything
   not declared there must not be written.
3. `docs/design.md` is the design. Change it in the same commit as any
   behaviour it describes.

## 3. Boundaries

In scope:
- Pulling the PDC emulator holder's `sidMap` entries and applying the
  difference to the local `idmap.ldb` in one transaction
- Keeping non-reference controllers in the provisional allocation range
- Invalidating the cache entries of changed mappings
- Recomputing the POSIX side of SYSVOL files from their stored NT descriptor
- A verification mode that reports divergence without changing anything

Out of scope:
- Copying SYSVOL files; that is the replicator's job
- RFC 2307 attributes, and any write to the directory or its schema
- Replacing `idmap.ldb` as a file, or restarting `samba-ad-dc`

Declared module dependencies: none.

## 4. Non-negotiable rules

- Python 3.11 or later.
- Runtime dependencies must exist as Debian packages in stable; never invoke
  `pip` at install or run time.
- `python3-samba` is not thread-safe. Use processes, not threads, and never
  open an ldb handle at import time.
- Never touch the fixed provisioning mappings (`S-1-5-7`, `<domain>-500`,
  `<domain>-513`): they point at local Unix accounts.
- Never run `samba-tool ntacl sysvolreset`: preserving custom ACLs is the
  reason this module exists.
- Do not invent Active Directory attributes, classes or object identifiers.
- Everything in English: code, identifiers, comments, documentation, commits.

## 5. Quality gates

- `modulekit validate .` must pass.
- `mypy --strict` and `pytest` must pass.
- Tests run on plain Debian in CI, never on a HardenSamba image.

## 6. Deliverables

- Debian packaging under `debian/`, producing an installable package.
- A manual installation path for a Debian system without the package archive.
- Documentation in `docs/`, kept current with every behaviour change.
