# Releases and the APT archive

A release is cut by hand and tested on a controller before it is published.
Publishing a final release puts the very package it carries into a signed APT
archive, `https://hardensamba.github.io/Harden-Box-For-Samba-AD-idmap-sync`,
from which controllers install and upgrade with `apt` (README, "Installation").
The archive, its workflow and its tools are those of samba-adws, with this
module's names.

GitHub Pages serves the archive under the repository's name and, unlike GitHub,
does not follow a rename: renaming the repository moves the archive, and every
controller must then change its APT source (README, "Installation").

## 1. Cutting a release

1. **The version**, in four places: `version:` in `MODULE.yaml`, `version` in
   `pyproject.toml`, the `.TH` line of `debian/samba-idmap-sync.8`, and a new
   `debian/changelog` entry. [`tests/test_packaging.py`](../tests/test_packaging.py)
   checks that they agree.
2. **The release commit** and an annotated tag `vX.Y.Z` on it, both pushed. The
   tag is the form the archive accepts: three numbers, no Debian revision. The
   commit reaches `main` through a pull request merged as a merge commit, not a
   squash, so that the tag stays in `main`'s history.
3. **The package**, built from that commit and checked:

   ```bash
   dpkg-buildpackage -us -uc -b
   lintian --fail-on error,warning ../samba-idmap-sync_<version>_all.deb
   ```

4. **A draft release** with that package attached, and notes that end with a
   `Checksum` section giving the line `sha256sum` prints for it, the file name
   without a directory:

   ```bash
   (cd .. && sha256sum samba-idmap-sync_<version>_all.deb)     # goes into the notes, as printed
   gh release create v<version> --draft --verify-tag --notes-file notes.md ../samba-idmap-sync_<version>_all.deb
   ```

5. **The owner** installs the draft's package on a controller, publishes the
   release, and approves the `release` run that appears in the Actions tab.

## 2. Publishing into the archive

Only final releases are served (owner's decision, 2026-12-18): a prerelease is
installed from its `.deb`. A release that becomes final, published as such or
turned from a prerelease into a release, starts
[`.github/workflows/release.yml`](../.github/workflows/release.yml), from the
workflow at the release's tag. Its one job runs in the `release` environment,
so it waits for the owner's approval. Then it:

1. downloads the release's package with
   [`tools/release/fetch_release_deb.sh`](../tools/release/fetch_release_deb.sh),
   which refuses it unless the release is published and final (not a draft,
   not a prerelease), carries exactly one `.deb`, named
   `samba-idmap-sync_X.Y.Z_all.deb` after the tag, whose control file says
   `samba-idmap-sync`, `X.Y.Z` and `all`, and whose sha256 the notes give on a
   line of their own;
2. runs `lintian --fail-on error` on it;
3. adds it to `pool/main/s/samba-idmap-sync/` on the `gh-pages` branch. A
   version already published keeps its bytes: the same file again changes
   nothing, and another file under the same version stops the run, since a
   second binary under one version is a Hash Sum mismatch on every client that
   cached the first;
4. regenerates and signs the indexes of the `trixie` suite with
   [`tools/release/apt_publish.sh`](../tools/release/apt_publish.sh), publishes
   the public key beside them as `hardensamba-samba-idmap-sync.gpg`, and
   verifies every `InRelease` with that public key alone. `bookworm` is not
   served: the module needs Samba 4.22, and bookworm has 4.17;
5. pushes the branch, and asks GitHub Pages to serve it.

The archive therefore serves the bytes the owner tested, never a second build of
the same version, and the checksum in the release notes holds for what `apt`
downloads. Pages caches for ten minutes, so a new version can take that long to
appear.

A release whose tagged commit does not contain `.github/workflows/release.yml`
starts nothing, and no run or error shows it: 0.2.0, tagged before the workflow
existed, is one. Publish such a release by hand, from `main`, once it is final:

```bash
gh workflow run release.yml --repo HardenSamba/Harden-Box-For-Samba-AD-idmap-sync --ref main -f tag=v<version>
```

Runs wait for approval one after the other, in the order they were started; a
run rejected or cancelled published nothing, and running it again is enough,
since the indexes are rebuilt from the pool.

## 3. Setting the archive up

The repository must be **public**: on the HardenSamba organisation's plan,
GitHub Pages and environments with required reviewers are offered for public
repositories only. The script checks it first.

Once, after the workflow reached `main`, the owner runs on a machine where `gh`
is logged in with the repository's admin rights:

```bash
sh tools/release/make_apt_signing_key.sh [v<version>]
```

It skips each step already done:

1. **The `release` environment.** Every job waits for the approval of whoever
   runs the script, and only version tags and `main` may deploy to it. Untick
   *Allow administrators to bypass configured protection rules* in the
   environment's settings once, by hand: the REST API documents no field for it.
2. **The `gh-pages` branch**, started with the archive's index page.
3. **GitHub Pages**, serving that branch.
4. **The signing key.** It is made in a temporary directory and stored only as
   the environment's secret `APT_SIGNING_KEY`, unless one is stored already:
   the script never makes a second key. It prints the fingerprint, which then
   goes into the README, "Installation", in place of "(not created yet)", so
   that a controller can check the key it fetched; the README's "not available
   yet" goes once the first package is served. The key is valid for five years and cannot be backed up: before
   it expires, delete the secret, run the script again, and update the README.
5. **A run of the workflow** for the tag given, by default the latest final
   release. With no final release yet, the step is skipped. A final release
   tagged on a commit that contains the workflow starts it when published; one
   tagged before, such as v0.2.0, starts nothing, and is published by running
   the script again with its tag, or the `gh workflow run` command of section 2,
   once it is final.

The script refuses to run while a repository-level `APT_SIGNING_KEY` exists,
which every writer could read, and stops when it cannot tell whether a secret
exists.

## 4. What CI checks

The `archive` job of `.github/workflows/ci.yml` builds the package on every
change, in a `debian:stable` container.
[`tests/package/test_apt_archive.sh`](../tests/package/test_apt_archive.sh)
publishes it with `tools/release/apt_publish.sh` into an archive signed by a
throwaway key, then checks that `apt` refuses a tampered `InRelease`, installs
the package from the archive and resolves its dependencies, and that the
installed version is the one `MODULE.yaml` declares.
[`tests/test_release_tooling.py`](../tests/test_release_tooling.py) checks that
the scripts parse and agree with the README on the pool, the key and the suite.

CI never runs the release workflow: it runs when a release becomes final, or
by hand from `main`, and either way waits for the owner's approval.
