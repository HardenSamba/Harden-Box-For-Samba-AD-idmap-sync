"""The release's shell tools parse, and agree on the archive they build and document."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = [
    "tools/release/apt_publish.sh",
    "tools/release/fetch_release_deb.sh",
    "tools/release/make_apt_signing_key.sh",
    "tests/package/test_apt_archive.sh",
]
POOL = "pool/main/s/samba-idmap-sync"
PUBLIC_KEY = "hardensamba-samba-idmap-sync.gpg"
REPOSITORY = "HardenSamba/Harden-Box-For-Samba-AD-idmap-sync"
ADDRESS = "https://hardensamba.github.io/Harden-Box-For-Samba-AD-idmap-sync"


# The text of one file of the repository.
def text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# Every release script is valid POSIX sh: only CI or the owner runs most of them.
@pytest.mark.parametrize("script", SCRIPTS)
def test_the_release_scripts_parse(script: str) -> None:
    result = subprocess.run(["sh", "-n", str(ROOT / script)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


# The workflow, the publisher and the CI test put the package in the same pool.
@pytest.mark.parametrize("path", [".github/workflows/release.yml",
                                  "tools/release/apt_publish.sh",
                                  "tests/package/test_apt_archive.sh"])
def test_the_pool_is_the_same_everywhere(path: str) -> None:
    assert POOL in text(path)


# The key the workflow publishes is the one the installation steps fetch, from
# that address, for the one suite the archive serves.
def test_the_documented_source_is_the_published_one() -> None:
    assert f"gpg --export \"$key\" > archive/{PUBLIC_KEY}" in text(".github/workflows/release.yml")
    assert f"{ADDRESS}/{PUBLIC_KEY}" in text("README.md")
    assert f"signed-by=/usr/share/keyrings/{PUBLIC_KEY}] {ADDRESS} trixie main" in text(
        "README.md")
    assert "SUITES='trixie'\n" in text("tools/release/apt_publish.sh")
    assert f"`{ADDRESS}`" in text("docs/release.md")


# The archive serves final releases only, as the owner decided: the workflow
# skips a prerelease and the fetch refuses one run by hand.
def test_prereleases_are_not_served() -> None:
    assert "types: [released]" in text(".github/workflows/release.yml")
    assert "!github.event.release.prerelease" in text(".github/workflows/release.yml")
    assert "'draft=false prerelease=false'" in text("tools/release/fetch_release_deb.sh")


# The setup script refuses a private repository, where the plan offers neither
# Pages nor an approved environment, and never reads a failed lookup as "no
# release".
def test_the_setup_checks_what_it_needs() -> None:
    setup = text("tools/release/make_apt_signing_key.sh")
    assert '[ "$VISIBILITY" = public ]' in setup
    assert 'absent "repos/$REPOSITORY/releases/latest"' in setup
    assert "2>/dev/null || true)}" not in setup
    assert f"REPOSITORY={REPOSITORY}\n" in setup
    assert f"REPOSITORY=${{GITHUB_REPOSITORY:-{REPOSITORY}}}\n" in text(
        "tools/release/fetch_release_deb.sh")


# The README gives the fingerprint of the archive's key, so a controller can
# check the key it fetched before trusting it.
def test_the_fingerprint_is_published() -> None:
    assert "\n184F0008422B0243A01277A85F38FEA729531C76\n" in text("README.md")
    assert "not created yet" not in text("README.md")


# The repository was renamed from samba-idmap-sync. GitHub redirects the old
# name only until it is taken again, and GitHub Pages does not redirect at all,
# so the tools, the packaging and the documentation name it as it is now.
@pytest.mark.parametrize("path", [
    "README.md", "docs/release.md", ".github/workflows/release.yml",
    "tools/release/make_apt_signing_key.sh", "tools/release/fetch_release_deb.sh",
    "tools/release/archive-index.html", "debian/control", "debian/copyright",
    "systemd/samba-idmap-sync.service", "systemd/samba-idmap-sync-serve.socket",
    "systemd/samba-idmap-sync-serve@.service"])
def test_the_repository_is_named_as_it_is_now(path: str) -> None:
    assert "HardenSamba/samba-idmap-sync" not in text(path)
