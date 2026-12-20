"""Static CI Guard: JS syntax check on every DAW script, Option+Shift shortcut collision detector,
and index.html asset integrity check (v1.8.0)."""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
JS_DIR = DAW_DIR / "js"
INDEX_HTML = DAW_DIR / "index.html"


class ShortcutsAndJsHygieneTest(unittest.TestCase):
    def test_all_daw_js_files_parse_cleanly_in_node(self):
        import os
        node = shutil.which("node")
        if not node:
            if os.environ.get("CI") == "true":
                self.fail("node is required in CI for JS syntax verification")
            self.skipTest("node not installed")
        bad = []
        for js in sorted(JS_DIR.glob("*.js")):
            proc = subprocess.run(
                [node, "--check", str(js)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_timeouts.scaled(15),
            )
            if proc.returncode != 0:
                bad.append(f"{js.name}: {(proc.stderr or proc.stdout).strip()[:200]}")
        self.assertEqual(bad, [], "JS syntax errors found:\n" + "\n".join(bad))

    def test_index_html_local_scripts_and_stylesheets_exist(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        missing = []
        for m in re.finditer(r'(?:src|href)="(css/[^"]+|js/[^"]+)"', html):
            rel = m.group(1)
            if not (DAW_DIR / rel).is_file():
                missing.append(rel)
        self.assertEqual(missing, [], f"Missing assets referenced in index.html: {missing}")

    def test_no_duplicate_option_shift_global_shortcuts(self):
        """Detect collisions among global Option+Shift+<Key> shortcuts across daw/js/*.js
        and ensure none use e.key (which breaks on macOS Option dead keys)."""
        pat_code = re.compile(
            r"altKey\s*&&\s*(?:e\.)?shiftKey[^\n]{0,120}e\.code\s*===\s*['\"](Key[A-Z])['\"]"
        )
        pat_key = re.compile(
            r"altKey\s*&&\s*(?:e\.)?shiftKey[^\n]{0,120}e\.key\s*===\s*['\"]([A-Za-z])['\"]"
        )
        owners: dict[str, list[str]] = {}
        bad_key_uses: list[str] = []
        for js in sorted(JS_DIR.glob("*.js")):
            text = js.read_text(encoding="utf-8", errors="replace")
            for m in pat_code.finditer(text):
                code = m.group(1)
                owners.setdefault(code, [])
                if js.name not in owners[code]:
                    owners[code].append(js.name)
            for line in text.splitlines():
                if pat_key.search(line) and "e.code" not in line:
                    m = pat_key.search(line)
                    bad_key_uses.append(f"{js.name}: e.key === '{m.group(1)}'")
        collisions = {k: v for k, v in owners.items() if len(v) > 1}
        self.assertEqual(
            collisions,
            {},
            f"Duplicate Option+Shift global shortcuts detected: {collisions}",
        )
        self.assertEqual(
            bad_key_uses,
            [],
            f"Option+Shift shortcuts must use e.code (not e.key, which fails on macOS): {bad_key_uses}",
        )

    def test_no_wkwebview_unsafe_window_prompt_in_daw_js(self) -> None:
        """macOS WKWebView returns null for window.prompt(); use HX.promptDialog() instead."""
        offenders: list[str] = []
        for path in sorted(JS_DIR.glob("*.js")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(text.splitlines(), 1):
                if "window.prompt(" in line and not line.strip().startswith("//"):
                    offenders.append(f"{path.name}:{idx}")
        self.assertEqual(
            offenders,
            [],
            f"WKWebView-unsafe window.prompt() found; replace with HX.promptDialog(): {offenders}",
        )


if __name__ == "__main__":
    unittest.main()
