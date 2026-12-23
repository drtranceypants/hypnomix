#!/bin/bash
# Sends a signed file to Apple's notary service, waits, and fails with Apple's own reasons unless it was accepted.
#   notarize.sh FILE.dmg --keychain-profile NAME
#   notarize.sh FILE.zip --apple-id ID --team-id TEAM --password PASSWORD
# A disk image also gets its ticket stapled and is then checked the way Gatekeeper will. A zip cannot be stapled.
# `notarytool submit --wait` alone is not enough: it can finish without an error although Apple answered "Invalid".
set -euo pipefail

file="${1:?usage: notarize.sh FILE CREDENTIALS...}"; shift
[ -f "$file" ] || { echo "notarize: no such file: $file" >&2; exit 1; }
[ $# -gt 0 ] || { echo "notarize: no credentials given" >&2; exit 1; }
answer="$(mktemp)"; trap 'rm -f "$answer"' EXIT
field() { plutil -extract "$1" raw -o - "$answer" 2>/dev/null || true; }

echo "-- notarising $(basename "$file") (minutes as a rule; a team's first ones can take hours)"
xcrun notarytool submit "$file" "$@" --wait --timeout "${HYPNOMIX_NOTARY_TIMEOUT:-2h}" --output-format json > "$answer" || true
id="$(field id)"; status="$(field status)"
if [ "$status" != "Accepted" ]; then
  echo "notarisation did not succeed: ${status:-no answer} (submission ${id:-none})" >&2
  cat "$answer" >&2
  if [ -n "$id" ]; then
    echo "-- Apple's log" >&2
    xcrun notarytool log "$id" "$@" >&2 || echo "no log yet. Apple may still be working on it; ask later with: xcrun notarytool log $id" >&2
  fi
  exit 1
fi
echo "accepted (submission $id)"
case "$file" in
  *.dmg)
    # the ticket can take a moment to reach the servers stapler asks
    for try in 1 2 3 4 5; do
      if xcrun stapler staple "$file"; then break; fi
      [ "$try" -lt 5 ] || { echo "the ticket could not be stapled" >&2; exit 1; }
      sleep "${HYPNOMIX_RETRY_WAIT:-$((try * 15))}"
    done
    xcrun stapler validate "$file"
    spctl --assess --type open --context context:primary-signature --verbose=2 "$file" ;;
esac
