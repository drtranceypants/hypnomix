#!/usr/bin/env python3
"""Operator CLI for HypnoDAW Remote Support (Tier 1 Diagnostics Pull + Tier 2 Ed25519-Signed Hotfix Push).

Usage:
  export HYPNOMIX_SUPPORT_ADMIN_TOKEN="<your SUPPORT_ADMIN_TOKEN>"
  python3 tools/support_cli.py pull HX-4K9-M2P --out /tmp/friend-diag.json
  python3 tools/support_cli.py push HX-4K9-M2P --key-file /path/to/ed25519.seed --summary "Fix Intel 3.5mm audio" hypnomix/app/daw.py
  python3 tools/support_cli.py status HX-4K9-M2P
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hypnomix.app import remote_support as RS  # noqa: E402

DEFAULT_RELAY = os.environ.get("HYPNOMIX_SUPPORT_URL") or "https://hypnodaw.bradfieldenterprises.org"


def _normalize_code(raw: str) -> str:
    return raw.upper().replace("HX-", "").replace("-", "").strip()


def _admin_token(explicit: str | None) -> str:
    tok = (explicit or os.environ.get("HYPNOMIX_SUPPORT_ADMIN_TOKEN") or "").strip()
    if not tok:
        raise SystemExit("Set HYPNOMIX_SUPPORT_ADMIN_TOKEN (or pass --admin-token).")
    return tok


def _req(relay: str, method: str, path: str, token: str, body: dict | None = None) -> dict:
    url = f"{relay.rstrip('/')}{path}"
    hdrs = {
        "X-Support-Admin": token,
        "User-Agent": "HypnoDAW-SupportCLI/1.0",
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {e.code}: {raw}") from e


def cmd_pull(args: argparse.Namespace) -> int:
    code = _normalize_code(args.code)
    tok = _admin_token(args.admin_token)
    res = _req(args.relay, "GET", f"/api/support/diagnostics?code={code}", tok)
    if args.out:
        out_p = Path(args.out).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        print(f"Saved full diagnostics to {out_p}")
    sess = res.get("session") or {}
    diag = res.get("diagnostics") or {}
    eng = diag.get("engine") or {}
    print(f"Session : HX-{code[:3]}-{code[3:]}  (app {sess.get('app_version')} · {sess.get('platform')}/{sess.get('arch')})")
    print(f"Hotfix  : {sess.get('hotfix_status')} {sess.get('hotfix_detail') or ''}".strip())
    print(f"Engine  : state={eng.get('state')} backend={eng.get('backend')} dummy={eng.get('dummy')} error={eng.get('error')}")
    if diag.get("latest_crash"):
        print(f"Crash   : {diag['latest_crash'].get('file')} ({diag['latest_crash'].get('mtime')})")
    if eng.get("log_tail"):
        print("--- Engine log (last 25 lines) ---")
        print("\n".join(eng["log_tail"][-25:]))
    if not args.out:
        print(f"\n(Pass --out /tmp/diag-{code}.json to save the full JSON including audio devices & crash stack.)")
    return 0


def cmd_push(args: argparse.Namespace) -> int:
    code = _normalize_code(args.code)
    tok = _admin_token(args.admin_token)
    seed_hex = Path(args.key_file).expanduser().read_text(encoding="utf-8").strip()
    files_map: dict[str, bytes] = {}
    for raw_f in args.files:
        p = Path(raw_f).expanduser().resolve()
        if not p.is_file():
            raise SystemExit(f"File not found: {p}")
        # Derive relative path under hypnomix/
        parts = p.parts
        if "hypnomix" in parts:
            idx = len(parts) - 1 - parts[::-1].index("hypnomix")
            rel = "/".join(parts[idx:])
        else:
            rel = raw_f
        files_map[rel] = p.read_bytes()

    bundle = RS.build_signed_hotfix_bundle(files_map, summary=args.summary, private_seed_hex=seed_hex,
                                             min_version=args.min_version)
    res = _req(args.relay, "POST", f"/api/support/hotfix?code={code}", tok, body=bundle)
    print(json.dumps(res, indent=2))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    code = _normalize_code(args.code)
    tok = _admin_token(args.admin_token)
    res = _req(args.relay, "GET", f"/api/support/diagnostics?code={code}", tok)
    print(json.dumps(res.get("session") or {}, indent=2))
    return 0


def cmd_stream(args: argparse.Namespace) -> int:
    code = _normalize_code(args.code)
    tok = _admin_token(args.admin_token)
    interval = max(2.0, float(args.interval or 4.0))
    seq = 0
    last_import = ""
    last_eng_line = ""
    print(f"Streaming live support session HX-{code[:3]}-{code[3:]} (Ctrl-C to stop)…", flush=True)
    try:
        while True:
            res = _req(args.relay, "GET", f"/api/support/stream?code={code}&since={seq}", tok)
            seq = max(seq, int(res.get("seq") or 0))
            for ev in res.get("events") or []:
                ts = str(ev.get("ts") or "")[-13:-5]
                lvl = str(ev.get("level") or "info").upper()
                src = str(ev.get("source") or "app")
                msg = str(ev.get("message") or "")
                print(f"[{ts}] [{lvl}:{src}] {msg}", flush=True)
            diag = res.get("diagnostics") or {}
            jobs = diag.get("import_jobs") or []
            if jobs:
                j = jobs[-1]
                sig = f"{j.get('state')}|{j.get('step')}/{j.get('total')}|{j.get('detail')}|{j.get('error')}"
                if sig != last_import:
                    last_import = sig
                    print(f"[IMPORT] {j.get('name')} ({j.get('state')}, {j.get('step')}/{j.get('total')}, {j.get('elapsed_s')}s): {j.get('detail') or j.get('error') or ''}", flush=True)
            eng_lines = (diag.get("engine") or {}).get("log_tail") or []
            if eng_lines and eng_lines[-1] != last_eng_line:
                if last_eng_line in eng_lines:
                    idx = len(eng_lines) - 1 - eng_lines[::-1].index(last_eng_line)
                    new_lines = eng_lines[idx + 1:]
                else:
                    new_lines = eng_lines[-5:]
                for ln in new_lines:
                    print(f"[ENGINE] {ln}", flush=True)
                last_eng_line = eng_lines[-1]
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nStopped stream.")
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="HypnoDAW Remote Support Operator CLI")
    ap.add_argument("--relay", default=DEFAULT_RELAY)
    ap.add_argument("--admin-token", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pull = sub.add_parser("pull", help="Pull Tier 1 diagnostics for a support code")
    p_pull.add_argument("code")
    p_pull.add_argument("--out", help="Optional path to save full JSON diagnostics")
    p_pull.set_defaults(func=cmd_pull)

    p_push = sub.add_parser("push", help="Sign and push a Tier 2 Ed25519 hotfix bundle")
    p_push.add_argument("code")
    p_push.add_argument("--key-file", required=True, help="Path to 64-char hex Ed25519 private seed")
    p_push.add_argument("--summary", required=True, help="Short plain-English description shown to the user")
    p_push.add_argument("--min-version", default="", help="Refuse it on an app older than this version")
    p_push.add_argument("files", nargs="+", help="Modified files under hypnomix/ to include in the hotfix")
    p_push.set_defaults(func=cmd_push)

    p_st = sub.add_parser("status", help="Check session & hotfix apply status")
    p_st.add_argument("code")
    p_st.set_defaults(func=cmd_status)

    p_str = sub.add_parser("stream", help="Livestream logs, import progress & bug reports in real time")
    p_str.add_argument("code")
    p_str.add_argument("--interval", type=float, default=4.0, help="Poll interval in seconds (default: 4)")
    p_str.set_defaults(func=cmd_stream)

    args = ap.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
