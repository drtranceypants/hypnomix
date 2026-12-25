#!/bin/bash
# Sends a signed file to Apple's notary service, waits, and fails with Apple's own reasons unless it was accepted.
#   notarize.sh FILE.dmg --keychain-profile NAME [--keychain FILE]
#   HYPNOMIX_NOTARY_SUBMISSION=ID notarize.sh FILE.dmg --keychain-profile NAME      # take up an earlier submission of this file
# A disk image also gets its ticket stapled and is then checked the way Gatekeeper will. A zip cannot be stapled.
# `notarytool submit --wait` alone is not enough: it can finish without an error although Apple answered "Invalid".
# The submission ID is printed before the wait, so a job that is cut off can still be followed up.
set -euo pipefail

file="${1:?usage: notarize.sh FILE CREDENTIALS...}"; shift
[ -f "$file" ] || { echo "notarize: no such file: $file" >&2; exit 1; }
[ $# -gt 0 ] || { echo "notarize: no credentials given" >&2; exit 1; }
answer="$(mktemp)"; trap 'rm -f "$answer"' EXIT
# On macOS 15 plutil writes what went wrong to the standard output: only what it says when it succeeds is the answer.
field() { local value; if value="$(plutil -extract "$1" raw -o - "$answer" 2>/dev/null)"; then echo "$value"; fi; }

id="${HYPNOMIX_NOTARY_SUBMISSION:-}"
if [ -z "$id" ]; then
  echo "-- notarising $(basename "$file") (minutes as a rule; a team's first ones can take hours)"
  xcrun notarytool submit "$file" "$@" --output-format json > "$answer" || true
  id="$(field id)"
  if [ -z "$id" ]; then
    echo "notarisation did not start: no answer with a submission ID" >&2
    cat "$answer" >&2
    exit 1
  fi
fi
echo "submission $id"
xcrun notarytool wait "$id" "$@" --timeout "${HYPNOMIX_NOTARY_TIMEOUT:-2h}" || true      # the answer that counts is asked for below
status=""
for try in 1 2 3; do
  xcrun notarytool info "$id" "$@" --output-format json > "$answer" || true
  status="$(field status)"
  [ -z "$status" ] || break
  [ "$try" -eq 3 ] || sleep "${HYPNOMIX_RETRY_WAIT:-$((try * 10))}"
done
case "$status" in
  Accepted) echo "accepted (submission $id)" ;;
  ""|"In Progress")
    echo "notarisation is not finished: ${status:-no answer} (submission $id). Apple goes on with it: do not build again yet." >&2
    echo "Ask later with: xcrun notarytool info $id" >&2
    exit 1 ;;
  *)
    echo "notarisation did not succeed: $status (submission $id)" >&2
    echo "-- Apple's log" >&2
    xcrun notarytool log "$id" "$@" >&2 || echo "no log yet; ask later with: xcrun notarytool log $id" >&2
    exit 1 ;;
esac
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
