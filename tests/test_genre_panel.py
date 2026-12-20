"""Genre Modes panel: menu in DJ Mode, shared genre panel, wiring, CSS floor and wiki."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
JS = DAW / "js"


def read(p):
    return Path(p).read_text(encoding="utf-8")


class GenrePanelTests(unittest.TestCase):
    def test_script_tags_order(self):
        html = read(DAW / "index.html")
        a = html.index('src="js/genre_data.js"')
        b = html.index('src="js/genres.js"')
        c = html.index('src="js/dj.js"')
        self.assertTrue(a < b < c)

    def test_dj_menu_and_dubstep(self):
        src = read(JS / "dj.js")
        self.assertIn("button#djModeBtnGenres", src)
        self.assertIn("Genres", src)
        self.assertIn("setRackMode('dubstep')", src)
        self.assertIn("HX.dubstep.renderInto(root, setRackMode)", src)
        self.assertIn("HX.genres.renderInto(root, setRackMode, state.genreId)", src)
        self.assertIn("button#djModeBtnDj", src)
        self.assertIn("Escape", src)
        self.assertIn("ArrowDown", src)

    def test_genres_js(self):
        src = read(JS / "genres.js")
        self.assertIn("'HypnoMix Genre FX'", src)
        self.assertIn("enabled: false", src)
        self.assertIn("throw: 23", src)
        self.assertIn("tapeStop: 24", src)
        self.assertIn("snapHome: 25", src)
        self.assertIn("% 1000", src)
        self.assertIn("plugin_set_parameter_by_index_value", src)
        self.assertIn("HX.genres = {", src)

    def test_node_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        for name in ("genres.js", "dj.js"):
            r = subprocess.run([node, "--check", str(JS / name)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_css_font_floor(self):
        css = read(DAW / "css" / "app.css")
        start = css.index("Genre Modes:")
        for m in re.finditer(r"font-size:\s*([\d.]+)px", css[start:]):
            self.assertGreaterEqual(float(m.group(1)), 10.5)

    def test_wiki(self):
        wiki = read(ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html")
        self.assertIn("Genre Modes", wiki)


if __name__ == "__main__":
    unittest.main()
