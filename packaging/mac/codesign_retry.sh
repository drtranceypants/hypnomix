#!/bin/bash
# codesign with the Developer ID and a time from Apple's timestamp server. One release signs hundreds of files, and the server
# refuses some of them at busy times: then this asks again instead of losing the build. Any other error stops at once.
#   HYPNOMIX_SIGN_ID="Developer ID Application: Name (TEAMID)" codesign_retry.sh [codesign options] FILE
set -euo pipefail
: "${HYPNOMIX_SIGN_ID:?set HYPNOMIX_SIGN_ID to the name of the certificate}"
[ $# -gt 0 ] || { echo "usage: codesign_retry.sh [codesign options] FILE" >&2; exit 1; }
for try in 1 2 3 4 5; do
  if said="$(codesign --force --timestamp --sign "$HYPNOMIX_SIGN_ID" "$@" 2>&1)"; then exit 0; fi
  # codesign's whole sentences: its messages also name the file, and a file can be called anything, "timestamp.dylib" too
  case "$said" in *"The timestamp service is not available"*|*"A timestamp was expected but was not found"*) ;; *) break ;; esac
  if [ "$try" -lt 5 ]; then echo "   the timestamp server did not answer; trying again ($try)"; sleep "${HYPNOMIX_RETRY_WAIT:-$((try * 10))}"; fi
done
echo "could not sign: $said" >&2
exit 1
