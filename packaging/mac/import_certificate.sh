#!/bin/bash
# CI only: puts the Developer ID certificate in a temporary keychain and checks that the signing name is really in it.
#   import_certificate.sh KEYCHAIN    (reads MACOS_CERT_P12, MACOS_CERT_PASSWORD, MACOS_SIGN_ID)
# When anything fails, the keychain is deleted again. When all is well, the job must delete it at its end.
set -euo pipefail
kc="${1:?usage: import_certificate.sh KEYCHAIN}"
p12="$(mktemp)"
finish() {
  local code=$?
  rm -f "$p12"
  if [ "$code" -ne 0 ]; then security delete-keychain "$kc" >/dev/null 2>&1 || true; fi
}
trap finish EXIT
security delete-keychain "$kc" >/dev/null 2>&1 || true      # left by a job that was cut off (a self-hosted Mac)
security create-keychain -p ci "$kc"
security set-keychain-settings -lut 21600 "$kc"
security unlock-keychain -p ci "$kc"
printf '%s' "$MACOS_CERT_P12" | base64 --decode > "$p12"
# `ps` shows a program's arguments to every user of the Mac, so the password goes in through standard input (security -i)
quoted() { local s="${1//\\/\\\\}"; printf '"%s"' "${s//\"/\\\"}"; }
printf 'import %s -f pkcs12 -k %s -P %s -T /usr/bin/codesign\n' "$(quoted "$p12")" "$(quoted "$kc")" "$(quoted "$MACOS_CERT_PASSWORD")" | security -i || {
  echo "::error::The .p12 could not be opened. Check MACOS_CERT_PASSWORD, and that MACOS_CERT_P12 is the whole file."
  exit 1; }
security set-key-partition-list -S apple-tool:,apple: -s -k ci "$kc" > /dev/null
security list-keychains -d user -s "$kc" $(security list-keychains -d user | tr -d '"')
# Read the whole answer first: `security | grep -q` can fail under pipefail although the name is there, because grep stops reading.
valid="$(security find-identity -v -p codesigning "$kc")"
case "$valid" in *"\"$MACOS_SIGN_ID\""*) exit 0 ;; esac
all="$(security find-identity -p codesigning "$kc")"
case "$all" in
  *"\"$MACOS_SIGN_ID\""*)
    echo "::error::The certificate MACOS_SIGN_ID is there with its private key, but macOS does not trust it. Either Apple's intermediate certificate (Developer ID Certification Authority, G2) is missing: export the .p12 again with it. Or the certificate has expired or was revoked." ;;
  *)
    echo "::error::There is no identity called MACOS_SIGN_ID in the .p12. Either the private key is missing: export the certificate together with its key. Or the name is not exactly the certificate's." ;;
esac
exit 1
