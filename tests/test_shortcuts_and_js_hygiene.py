"""Static CI Guard: JS syntax check on every DAW script, Option+Shift shortcut collision detector,
and index.html asset integrity check (v1.8.0)."""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
JS_DIR = DAW_DIR / "js"
INDEX_HTML = DAW_DIR / "index.html"


class ShortcutsAndJsHygieneTest(unittest.TestCase):
    def test_all_daw_js_files_parse_cleanly_in_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        bad = []
        for js in sorted(JS_DIR.glob("*.js")):
            proc = subprocess.run(
                [node, "--check", str(js)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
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
        """Detect collisions among global Option+Shift+<Key> shortcuts across daw/js/*.js."""
        pat = re.compile(
            r"altKey\s*&&\s*e\.shiftKey[^\n]{0,90}e\.code\s*===\s*['\"](Key[A-Z])['\"]"
        )
        owners: dict[str, list[str]] = {}
        for js in sorted(JS_DIR.glob("*.js")):
            text = js.read_text(encoding="utf-8", errors="replace")
            for m in pat.finditer(text):
                code = m.group(1)
                owners.setdefault(code, [])
                if js.name not in owners[code]:
                    owners[code].append(js.name)
        collisions = {k: v for k, v in owners.items() if len(v) > 1}
        self.assertEqual(
            collisions,
            {},
            f"Duplicate Option+Shift global shortcuts detected: {collisions}",
        )


if __name__ == "__main__":
    unittest.main()
