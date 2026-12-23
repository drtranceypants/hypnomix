#!/bin/bash
# Stops a release early when the signing secrets are incomplete or do not belong together. Prints names, never values.
# Reads MACOS_CERT_P12, MACOS_CERT_PASSWORD, MACOS_SIGN_ID, APPLE_ID, APPLE_TEAM_ID and APPLE_APP_PASSWORD.
# All six: signed and notarised. None: the ad hoc build, as before. Anything between used to publish an app Gatekeeper blocks.
set -euo pipefail

names=(MACOS_CERT_P12 MACOS_CERT_PASSWORD MACOS_SIGN_ID APPLE_ID APPLE_TEAM_ID APPLE_APP_PASSWORD)
missing=()
for n in "${names[@]}"; do [ -n "${!n:-}" ] || missing+=("$n"); done
if [ "${#missing[@]}" -eq "${#names[@]}" ]; then
  echo "::warning::No signing secrets: this build is ad hoc, and macOS will block it on first launch."
  exit 0
fi
if [ "${#missing[@]}" -gt 0 ]; then
  echo "::error::Some signing secrets are missing: ${missing[*]}. Set all six, or none."
  exit 1
fi
bad() { echo "::error::$1"; failed=1; }
failed=0
[[ "$APPLE_TEAM_ID" =~ ^[A-Z0-9]{10}$ ]] || bad "APPLE_TEAM_ID is not a 10-character team ID."
[[ "$MACOS_SIGN_ID" =~ ^"Developer ID Application: ".+" ("[A-Z0-9]{10}")"$ ]] || bad "MACOS_SIGN_ID must look like: Developer ID Application: Company Name (TEAMID)"
[[ "$MACOS_SIGN_ID" == *"($APPLE_TEAM_ID)" ]] || bad "MACOS_SIGN_ID and APPLE_TEAM_ID name different teams."
[[ "$APPLE_ID" == *@*.* ]] || bad "APPLE_ID is not an email address."
[[ "$APPLE_APP_PASSWORD" =~ ^[a-z]{4}-[a-z]{4}-[a-z]{4}-[a-z]{4}$ ]] || bad "APPLE_APP_PASSWORD is not an app-specific password (xxxx-xxxx-xxxx-xxxx)."
# a DER file starts with a SEQUENCE; this catches a path or a PEM pasted by mistake
[ "$(printf '%s' "$MACOS_CERT_P12" | base64 --decode 2>/dev/null | head -c 1 | xxd -p)" = "30" ] || bad "MACOS_CERT_P12 is not a base64-encoded .p12 file."
[ "$failed" -eq 0 ] && echo "All six signing secrets are set and belong to one team."
exit "$failed"
