#!/usr/bin/env python3
"""Sign or verify a release's SHA256SUMS.txt with an Ed25519 publisher key.

Private keys are never stored in this repository. Keep the 32-byte private key seed
(raw 32 bytes or 64 hex characters) in a private file outside the checkout.

  python tools/sign_sums.py SHA256SUMS.txt --key /path/to/publisher.key
  python tools/sign_sums.py --verify SHA256SUMS.txt --sig SHA256SUMS.txt.sig
  python tools/sign_sums.py --check-release-key
  python tools/sign_sums.py --keygen /path/to/publisher.key
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hypnomix.app import _ed25519, update


def load_seed(path: Path) -> bytes:
    raw = path.read_bytes()
    if len(raw) == 32:
        return raw
    text = raw.decode("utf-8", errors="strict").strip()
    if re.fullmatch(r"[0-9a-fA-F]{64}", text):
        return bytes.fromhex(text)
    raise ValueError("private key file must be 32 raw bytes or 64 hex characters")


def sign_file(sums_path: Path, key_path: Path, out_path: Path | None = None) -> Path:
    seed = load_seed(key_path)
    sig = _ed25519.sign(seed, sums_path.read_bytes())
    dest = out_path or Path(str(sums_path) + ".sig")
    dest.write_text(sig.hex() + "\n", encoding="utf-8")
    return dest


def verify_file(sums_path: Path, sig_path: Path, pubkey_hex: str | None = None) -> bool:
    key = pubkey_hex or update.PUBLISHER_PUBLIC_KEY
    return update.verify_sums_signature(sums_path.read_bytes(), sig_path.read_bytes(), pubkey_hex=key)


def generate_key(out_path: Path) -> str:
    if out_path.exists():
        raise FileExistsError(f"refusing to overwrite existing key file: {out_path}")
    seed = os.urandom(32)
    fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(seed.hex() + "\n")
    return _ed25519.public_key(seed).hex()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sign or verify SHA256SUMS.txt with an Ed25519 publisher key.")
    ap.add_argument("sums", nargs="?", help="Path to SHA256SUMS.txt")
    ap.add_argument("--key", help="Path to the private key seed file (32 raw bytes or 64 hex chars)")
    ap.add_argument("--out", help="Output signature path (default: <sums>.sig)")
    ap.add_argument("--verify", action="store_true", help="Verify a signature instead of signing")
    ap.add_argument("--sig", help="Signature file path for --verify (default: <sums>.sig)")
    ap.add_argument("--pubkey", help="Override 64-char hex public key for --verify")
    ap.add_argument("--check-release-key", action="store_true",
                    help="Exit 0 only if update.PUBLISHER_PUBLIC_KEY is a real key (not the placeholder)")
    ap.add_argument("--keygen", help="Write a new 32-byte hex private key to this path (mode 0600) and print the public key")
    args = ap.parse_args(argv)

    if args.check_release_key:
        try:
            update.check_release_key()
        except RuntimeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print("ok: publisher public key is set")
        return 0

    if args.keygen:
        pub = generate_key(Path(args.keygen))
        print(pub)
        return 0

    if not args.sums:
        ap.error("path to SHA256SUMS.txt is required")

    sums_path = Path(args.sums)
    if args.verify:
        sig_path = Path(args.sig) if args.sig else Path(str(sums_path) + ".sig")
        try:
            good = verify_file(sums_path, sig_path, pubkey_hex=args.pubkey)
        except OSError as e:                    # a missing list or signature is a plain failure, not a traceback
            print(f"error: could not read {e.filename or e}: {e.strerror or e}", file=sys.stderr)
            return 1
        if good:
            print("ok: signature verified")
            return 0
        print("error: signature verification failed", file=sys.stderr)
        return 1

    if not args.key:
        ap.error("--key is required when signing")
    try:
        dest = sign_file(sums_path, Path(args.key), Path(args.out) if args.out else None)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(dest)
    # A signature made with another key than the one this app ships would be refused by every installed app (and by
    # publish-release): said now, before it is uploaded. The key file itself is never printed.
    if not args.pubkey and not verify_file(sums_path, dest):
        print("warning: this signature does not verify against PUBLISHER_PUBLIC_KEY in hypnomix/app/update.py: "
              "wrong key file? Installed apps will refuse this release.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
