#!/bin/bash
# CI only: saves the notary credentials as a profile in the job's temporary keychain, so they go when it is deleted.
#   save_notary_credentials.sh PROFILE KEYCHAIN    (reads APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD)
# Use it with: notarize.sh FILE --keychain-profile PROFILE --keychain KEYCHAIN
set -euo pipefail
profile="${1:?usage: save_notary_credentials.sh PROFILE KEYCHAIN}" kc="${2:?usage: save_notary_credentials.sh PROFILE KEYCHAIN}"
# `ps` shows a program's arguments to every user of the Mac, so the password goes in through standard input. notarytool only
# reads it there when it has no terminal to ask on, hence the new session (a runner started by hand has a terminal).
printf '%s\n' "$APPLE_APP_PASSWORD" | python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' \
  xcrun notarytool store-credentials "$profile" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --keychain "$kc"
