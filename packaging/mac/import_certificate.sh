#!/bin/bash
# CI only: puts the Developer ID certificate in a temporary keychain and checks that the signing name is really in it.
#   import_certificate.sh KEYCHAIN    (reads MACOS_CERT_P12, MACOS_CERT_PASSWORD, MACOS_SIGN_ID)
set -euo pipefail
kc="${1:?usage: import_certificate.sh KEYCHAIN}"
security create-keychain -p ci "$kc"
security set-keychain-settings -lut 21600 "$kc"
security unlock-keychain -p ci "$kc"
p12="$(mktemp)"; trap 'rm -f "$p12"' EXIT
printf '%s' "$MACOS_CERT_P12" | base64 --decode > "$p12"
security import "$p12" -f pkcs12 -k "$kc" -P "$MACOS_CERT_PASSWORD" -T /usr/bin/codesign
security set-key-partition-list -S apple-tool:,apple: -s -k ci "$kc" > /dev/null
security list-keychains -d user -s "$kc" $(security list-keychains -d user | tr -d '"')
security find-identity -v -p codesigning "$kc" | grep -qF "\"$MACOS_SIGN_ID\"" || {
  echo "::error::The certificate has no valid identity called MACOS_SIGN_ID. Export the certificate together with its private key."
  exit 1; }
