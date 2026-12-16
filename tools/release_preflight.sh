#!/usr/bin/env bash
# Checks to run on a release branch before the release is tagged (packaging/README.md, "Releases"):
#   1. the version is the same in every file that carries it,
#   2. the real-browser geometry tests pass with Playwright's own Chromium, as on CI (tools/browser_ci_check.py),
#   3. the branch is pushed and its `tests` run on GitHub succeeded for this exact commit.
# Usage: tools/release_preflight.sh 1.7.0                  all three
#        tools/release_preflight.sh 1.7.0 --versions-only  step 1 only (offline: no browser, no GitHub)
set -euo pipefail
ver="${1:?usage: tools/release_preflight.sh X.Y.Z [--versions-only]}"
only_versions=0
[[ "${2:-}" == "--versions-only" ]] && only_versions=1
cd "$(dirname "$0")/.."
fail=0
say() { printf '%s\n' "$*"; }
[[ "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { say "the version must look like X.Y.Z, not '$ver'"; exit 2; }
vre="${ver//./\\.}"                                     # the version as a regular expression (dots literal)

say "1. Version $ver in every file that carries it"
grep -q "^version = \"$vre\"" pyproject.toml || { say "   pyproject.toml does not say $ver"; fail=1; }
grep -q "__version__ = \"$vre\"" hypnomix/__init__.py || { say "   hypnomix/__init__.py does not say $ver"; fail=1; }
grep -q "\"version\": \"$vre\"" .claude-plugin/plugin.json || { say "   .claude-plugin/plugin.json does not say $ver"; fail=1; }
grep -q "^## \[$vre\]" CHANGELOG.md || { say "   CHANGELOG.md has no [$ver] section"; fail=1; }
# the newest released section of the changelog is this one (an older number above it means the new notes went to the wrong place)
# (grep -m1, not grep | head: under pipefail a grep cut off by head, or no section at all, would end the script unsaid)
newest="$(grep -m1 -E '^## \[[0-9]+\.[0-9]+\.[0-9]+\]' CHANGELOG.md | sed -E 's/^## \[([^]]+)\].*/\1/' || true)"
[[ "$newest" == "$ver" ]] || { say "   CHANGELOG.md: the newest released section is [$newest], not [$ver]"; fail=1; }
# the README's release notes name this version
grep -q "^## What's new in v$vre\b" README.md || { say "   README.md has no \"## What's new in v$ver\" section"; fail=1; }
# the Mac Info.plist templates (macapp/build.sh, packaging/mac/build_dmg.sh) and the Windows installer take the version
# from pyproject.toml when they build; a number written into them by hand would ship a stale version
for f in macapp/build.sh packaging/mac/build_dmg.sh; do
  [[ -f "$f" ]] || continue
  grep -q 'version="$(sed -n .s/^version = ' "$f" || { say "   $f no longer reads the version from pyproject.toml"; fail=1; }
  if grep -E 'CFBundleShortVersionString</key><string>[0-9]' "$f" >/dev/null; then
    say "   $f writes a fixed CFBundleShortVersionString instead of \$version"; fail=1
  fi
done
if [[ -f packaging/windows/build.ps1 ]]; then
  grep -q 'pyproject.toml' packaging/windows/build.ps1 || { say "   packaging/windows/build.ps1 no longer reads the version from pyproject.toml"; fail=1; }
fi
if [[ -f packaging/windows/hypnomix.iss ]]; then
  iss="$(sed -n 's/^ *#define AppVersion "\(.*\)"/\1/p' packaging/windows/hypnomix.iss | head -1 || true)"
  [[ -z "$iss" || "$iss" == "0.0.0" || "$iss" == "$ver" ]] || { say "   packaging/windows/hypnomix.iss defaults AppVersion to $iss (build.ps1 passes the real one: keep 0.0.0)"; fail=1; }
fi
if (( only_versions )); then
  if (( fail )); then say "Versions: not consistent."; exit 1; fi
  say "Versions: $ver everywhere."; exit 0
fi

say "2. Browser geometry tests with Playwright's Chromium (as on CI)"
uv run --no-project --with playwright --with pytest python -m playwright install chromium >/dev/null
uv run --no-project --with-editable . --with playwright --with pytest python tools/browser_ci_check.py || fail=1   # with the app's own dependencies (numpy...), as CI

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
