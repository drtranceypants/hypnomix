# Security policy

## Report a vulnerability

Report it privately. On the repository's page, open the **Security** tab and choose **Report a vulnerability**.
That opens a private advisory that only the maintainer can read. Please do not open a public issue for it.

## Supported versions

Only the latest release gets security fixes.

## What the local server exposes

HypnoMix runs its app server on 127.0.0.1 only, so other computers on your network cannot reach it.
Each time the app starts it makes a new access token, and the app's pages and tools must present that token.
