#!/bin/sh
#
# Sets up the signed APT archive once, and publishes a release into it. Run by
# the owner of the archive, on a machine where gh is logged in with the
# repository's admin rights, after the release workflow reached the default
# branch:
#
#   sh tools/release/make_apt_signing_key.sh [tag]
#
# In order, each step skipped when already done:
#   1. the "release" environment: the runner's approval for every job, and
#      only version tags (a published release) and main (a run by hand);
#   2. the gh-pages branch, started with the archive's index page;
#   3. GitHub Pages, serving that branch;
#   4. the signing key, made here and stored only in the environment's secret;
#   5. a run of the release workflow for the tag, by default the latest final
#      release; skipped when there is none yet.
# The repository must be public: on the organisation's plan, GitHub Pages and
# environments with required reviewers are offered for public repositories only.
# So a run that stopped halfway is simply run again.
#
# A writer of the repository can neither read the key from a workflow of their
# own nor sign a release alone. The private key exists only in a temporary
# directory and in that secret; it is never printed and never kept here.
# Clients trust the public half, which the workflow publishes beside the
# archive, so replacing the key means every client fetches it again: this
# never makes a second key, and stops when it cannot tell whether one exists.

set -eu

REPOSITORY=HardenSamba/Harden-Box-For-Samba-AD-idmap-sync
ENVIRONMENT=release
IDENTITY='HardenSamba samba-idmap-sync archive'
HERE=$(cd "$(dirname "$0")" && pwd)

fail() {
    echo "make_apt_signing_key: $*" >&2
    exit 1
}

# Succeeds when gh answers that $1 does not exist, fails when it does, and stops
# the script on any other answer, so an error is never read as "absent".
absent() {
    if answer=$(gh api "$1" 2>&1); then
        return 1
    fi
    case $answer in
        *'(HTTP 404)'*) return 0 ;;
        *) fail "cannot tell whether $1 exists: $answer" ;;
    esac
}

VISIBILITY=$(gh api "repos/$REPOSITORY" --jq .visibility)
[ "$VISIBILITY" = public ] \
    || fail "$REPOSITORY is $VISIBILITY: GitHub Pages and the approved release environment need a public repository on this plan."
gh api "repos/$REPOSITORY/contents/.github/workflows/release.yml" >/dev/null 2>&1 \
    || fail "release.yml is not on the default branch of $REPOSITORY yet; merge it first."
absent "repos/$REPOSITORY/actions/secrets/APT_SIGNING_KEY" \
    || fail "a repository secret APT_SIGNING_KEY exists, which every writer can read. Remove it first: gh secret delete APT_SIGNING_KEY --repo $REPOSITORY"
# The latest final release, never a draft or a prerelease. None is a 404; any
# other error stops the script rather than being read as "none".
TAG=${1:-}
if [ -z "$TAG" ] && ! absent "repos/$REPOSITORY/releases/latest"; then
    TAG=$(gh api "repos/$REPOSITORY/releases/latest" --jq .tag_name)
fi
LOGIN=$(gh api user --jq .login)
USER_ID=$(gh api user --jq .id)

echo "1. The $ENVIRONMENT environment, approved by $LOGIN"
printf '{"reviewers":[{"type":"User","id":%s}],"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' \
    "$USER_ID" \
    | gh api -X PUT "repos/$REPOSITORY/environments/$ENVIRONMENT" --input - >/dev/null
POLICIES=$(gh api "repos/$REPOSITORY/environments/$ENVIRONMENT/deployment-branch-policies" \
    --jq '.branch_policies[] | "\(.type):\(.name)"')
for policy in tag:v* branch:main; do
    if ! printf '%s\n' "$POLICIES" | grep -qxF "$policy"; then
        gh api -X POST "repos/$REPOSITORY/environments/$ENVIRONMENT/deployment-branch-policies" \
            -f "name=${policy#*:}" -f "type=${policy%%:*}" >/dev/null
    fi
done
echo "   Untick 'Allow administrators to bypass configured protection rules' once, at"
echo "   https://github.com/$REPOSITORY/settings/environments, so that no admin deploys unapproved."

echo "2. The gh-pages branch"
if ! gh api "repos/$REPOSITORY/branches/gh-pages" >/dev/null 2>&1; then
    START=$(mktemp -d)
    git -C "$START" init -q
    git -C "$START" checkout -q --orphan gh-pages
    cp "$HERE/archive-index.html" "$START/index.html"
    : > "$START/.nojekyll"
    git -C "$START" add index.html .nojekyll
    git -C "$START" -c user.name="$LOGIN" -c user.email="$USER_ID+$LOGIN@users.noreply.github.com" \
        commit -q -m 'Start the APT archive'
    git -C "$START" -c credential.helper= -c 'credential.helper=!gh auth git-credential' \
        push -q "https://github.com/$REPOSITORY.git" gh-pages
    rm -rf "$START"
fi

echo "3. GitHub Pages, from gh-pages"
if ! gh api "repos/$REPOSITORY/pages" >/dev/null 2>&1; then
    gh api -X POST "repos/$REPOSITORY/pages" -f 'source[branch]=gh-pages' -f 'source[path]=/' >/dev/null
fi

echo "4. The signing key"
if absent "repos/$REPOSITORY/environments/$ENVIRONMENT/secrets/APT_SIGNING_KEY"; then
    GNUPGHOME=$(mktemp -d)
    export GNUPGHOME
    trap 'gpgconf --kill all 2>/dev/null || true; rm -rf "$GNUPGHOME"' EXIT
    # A fatal signal does not run the EXIT trap in every shell, and this directory is
    # about to hold an unencrypted private key.
    trap 'exit 1' HUP INT TERM
    chmod 700 "$GNUPGHOME"
    # chmod does nothing under Git Bash, where the directory inherits the ACL of %TEMP%.
    if command -v icacls >/dev/null 2>&1 && command -v cygpath >/dev/null 2>&1; then
        icacls "$(cygpath -w "$GNUPGHOME")" /inheritance:r /grant:r "$USERNAME:(OI)(CI)F" >/dev/null
    fi
    gpg --batch --quiet --passphrase '' --quick-generate-key "$IDENTITY" rsa4096 sign 5y
    gpg --batch --armor --export-secret-keys "$IDENTITY" \
        | gh secret set APT_SIGNING_KEY --repo "$REPOSITORY" --env "$ENVIRONMENT"
    echo "Signing key fingerprint, the one clients will trust:"
    gpg --batch --list-keys --with-colons "$IDENTITY" | awk -F: '/^fpr:/ { print $10; exit }'
else
    echo "   Already stored: kept, since replacing it means every client fetches the new public key."
fi

if [ -z "$TAG" ]; then
    echo "5. No final release yet. A final release tagged on a commit that contains"
    echo "   release.yml starts the workflow when it is published. One tagged before,"
    echo "   such as v0.2.0, starts nothing: once it is final, run this script again or:"
    echo "     gh workflow run release.yml --repo $REPOSITORY --ref main -f tag=vX.Y.Z"
    exit 0
fi
echo "5. The release of $TAG"
gh workflow run release.yml --repo "$REPOSITORY" --ref main -f "tag=$TAG"
echo "Started. Approve its deployment on the run's page:"
echo "  https://github.com/$REPOSITORY/actions/workflows/release.yml"
