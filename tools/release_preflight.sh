#!/usr/bin/env bash
# Checks to run on a release branch before the release is tagged (packaging/README.md, "Releases"):
#   1. the version is the same in every file that carries it,
#   2. the real-browser geometry tests pass with Playwright's own Chromium, as on CI (tools/browser_ci_check.py),
#   3. the branch is pushed and its `tests` run on GitHub succeeded for this exact commit.
# Usage: tools/release_preflight.sh 1.7.0
set -euo pipefail
ver="${1:?usage: tools/release_preflight.sh X.Y.Z}"
cd "$(dirname "$0")/.."
fail=0
say() { printf '%s\n' "$*"; }

say "1. Version $ver in pyproject.toml, hypnomix/__init__.py, .claude-plugin/plugin.json and CHANGELOG.md"
grep -q "^version = \"$ver\"" pyproject.toml || { say "   pyproject.toml does not say $ver"; fail=1; }
grep -q "__version__ = \"$ver\"" hypnomix/__init__.py || { say "   hypnomix/__init__.py does not say $ver"; fail=1; }
grep -q "\"version\": \"$ver\"" .claude-plugin/plugin.json || { say "   .claude-plugin/plugin.json does not say $ver"; fail=1; }
grep -q "^## \[$ver\]" CHANGELOG.md || { say "   CHANGELOG.md has no [$ver] section"; fail=1; }

say "2. Browser geometry tests with Playwright's Chromium (as on CI)"
uv run --no-project --with playwright --with pytest python -m playwright install chromium >/dev/null
uv run --no-project --with playwright --with pytest python tools/browser_ci_check.py || fail=1

say "3. The tests workflow on GitHub for this commit"
sha=$(git rev-parse HEAD)
branch=$(git rev-parse --abbrev-ref HEAD)
if [[ "$(git rev-parse "@{u}" 2>/dev/null || true)" != "$sha" ]]; then
  say "   $branch is not pushed at $sha: git push -u origin $branch, wait for the tests run, then run this again"; fail=1
else
  state=$(gh api "repos/{owner}/{repo}/actions/workflows/tests.yml/runs?head_sha=$sha&per_page=1" \
    --jq '.workflow_runs[0] | if . == null then "no run yet" else (.conclusion // .status) end')
  say "   tests for $sha: $state"
  [[ "$state" == success ]] || fail=1
fi

if (( fail )); then say "Not ready to tag."; exit 1; fi
say "Ready: git switch main && git merge --ff-only $branch && git push origin main && git tag -a v$ver -m v$ver && git push origin v$ver"
