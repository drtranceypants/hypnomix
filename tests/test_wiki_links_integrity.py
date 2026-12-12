"""Wiki link integrity: zero broken internal links, zero broken anchors, zero empty articles.

Two outputs are checked, both built from the same sources (hypnomix/app/wiki.py):

  * the app's Wiki tab and the site's /wiki/ (the article HTML): every `data-wiki="id"` names an article, every
    `data-jump="anchor"` names an element id in the same article, every `/wiki/assets/...` picture exists, and no article
    is empty;
  * the GitHub wiki (hypnomix/app/wiki_github.py, built into a temporary folder): every relative link names a page that
    was built (or a file in the build), every `Page#anchor` and `#anchor` names a heading (GitHub's slugs, duplicates
    numbered -1, -2 ...) or an explicit id on that page, every link to the site's `/wiki/#id` names an article, and no
    page is empty.

The same checker runs in .github/workflows/wiki.yml on the folder it is about to push, before pushing:

    python3 tests/test_wiki_links_integrity.py --check-dir DIR

(standard library only, like the wiki build itself). It prints each broken link and exits 1 when there is one.
"""
from __future__ import annotations

import html
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SITE_WIKI = re.compile(r"^https://hypnomix\.bradfieldenterprises\.org/wiki/(?:#([\w.:-]*))?$")
MD_LINK = re.compile(r"(?<!\\)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HTML_HREF = re.compile(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["']""", re.I)
EXPLICIT_ID = re.compile(r"""<[a-z][^>]*\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)
FENCE = re.compile(r"(?ms)^(```|~~~).*?^\1\s*$")
INLINE_CODE = re.compile(r"`[^`\n]*`")
MIN_PAGE_CHARS = 60


def gh_slug(text: str) -> str:
    from hypnomix.app.wiki_github import gh_slug as slug
    return slug(text)


def heading_text(raw: str) -> str:
    """What GitHub slugs: the heading's text without Markdown marks, links reduced to their text, tags dropped."""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"[*_`~]", "", t)
    return html.unescape(t).strip().rstrip("#").strip()


def page_anchors(md: str) -> set[str]:
    body = FENCE.sub("", md)
    seen: dict[str, int] = {}
    out = set()
    for m in re.finditer(r"(?m)^ {0,3}(#{1,6})\s+(.+?)\s*$", body):
        s = gh_slug(heading_text(m.group(2)))
        n = seen.get(s, 0)
        out.add(s if n == 0 else f"{s}-{n}")
        seen[s] = n + 1
    for m in re.finditer(r"(?m)^(.+)\n(=+|-+)\s*$", body):             # setext headings
        if m.group(1).strip() and not m.group(1).lstrip().startswith(("|", "-", "*", ">")):
            out.add(gh_slug(heading_text(m.group(1))))
    out |= set(EXPLICIT_ID.findall(body))
    return out


def links_of(md: str) -> list[str]:
    body = INLINE_CODE.sub("", FENCE.sub("", md))
    return MD_LINK.findall(body) + HTML_HREF.findall(body)


def article_ids() -> set[str]:
    from hypnomix.app import wiki as W
    return {a["id"] for a in W.local()}


def check_dir(d: Path, ids: set[str] | None = None) -> list[str]:
    """Every problem in a built GitHub wiki folder, as 'Page.md: ...' lines."""
    d = Path(d)
    pages = {p.stem: p.read_text(encoding="utf-8") for p in d.glob("*.md")}
    files = {p.name for p in d.iterdir() if p.is_file()}
    lower = {k.lower(): k for k in pages}                                  # GitHub wiki page names are case-insensitive
    anchors = {k: page_anchors(v) for k, v in pages.items()}
    if ids is None:
        ids = article_ids()
    bad = []
    if "Home" not in pages:
        bad.append("Home.md: missing")
    for name, md in sorted(pages.items()):
        if not name.startswith("_"):
            text = re.sub(r"\s+", " ", re.sub(r"[#*_>|`-]", " ", md)).strip()
            if len(text) < MIN_PAGE_CHARS:
                bad.append(f"{name}.md: empty page ({len(text)} characters)")
        for raw in links_of(md):
            url = html.unescape(raw)
            m = SITE_WIKI.match(url)
            if m:
                if m.group(1) and m.group(1) not in ids:
                    bad.append(f"{name}.md: link to the site's wiki names no article: {url}")
                continue
            if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) or url.startswith("//"):
                continue                                                   # https:, mailto:, ... : not ours to check offline
            if url.startswith("/"):
                bad.append(f"{name}.md: a root-relative link does not work in a GitHub wiki: {url}")
                continue
            target, _, frag = url.partition("#")
            target = target.split("?")[0]
            if target:
                key = target[:-3] if target.endswith(".md") else target
                page = lower.get(key.lower())
                if page is None:
                    if target in files:
                        continue
                    bad.append(f"{name}.md: link to a page that was not built: {url}")
                    continue
            else:
                page = name
            if frag and frag not in anchors[page] and frag.lower() not in anchors[page]:
                bad.append(f"{name}.md: no heading or id #{frag} on {page}.md ({url})")
    return bad


def check_articles(arts) -> list[str]:
    """Every problem in the app/site article HTML."""
    ids = {a["id"] for a in arts}
    assets = ROOT / "hypnomix" / "app" / "wiki" / "assets"
    bad = []
    for a in arts:
        h = a.get("html") or ""
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()
        if len(text) < MIN_PAGE_CHARS:
            bad.append(f"{a['id']}: empty article ({len(text)} characters)")
        if not (a.get("title") or "").strip():
            bad.append(f"{a['id']}: no title")
        for v in re.findall(r'data-wiki="([^"]*)"', h):
            if v.split("#")[0] not in ids:
                bad.append(f"{a['id']}: data-wiki names no article: {v}")
        own = set(re.findall(r'\bid="([^"]+)"', h))
        for v in re.findall(r'data-jump="([^"]*)"', h):
            if v not in own:
                bad.append(f"{a['id']}: data-jump names no element of the article: {v}")
        for v in re.findall(r'(?:src|poster|href)="(/wiki/assets/[^"?#]+)"', h):
            if not (assets / v[len("/wiki/assets/"):]).is_file():
                bad.append(f"{a['id']}: missing picture {v}")
    if len(ids) != len(arts):
        bad.append(f"{len(arts) - len(ids)} articles share an id")
    return bad


class AppAndSiteArticles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hypnomix.app import wiki as W
        cls.arts = W.local()

    def test_there_are_articles(self):
        self.assertGreater(len(self.arts), 100)

    def test_no_broken_internal_link_anchor_or_picture_and_no_empty_article(self):
        bad = check_articles(self.arts)
        self.assertEqual(bad, [], f"{len(bad)} problems in the wiki articles:\n" + "\n".join(bad[:80]))


class GitHubWikiBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hypnomix.app import wiki_github as G
        cls.td = tempfile.TemporaryDirectory()
        cls.out = Path(cls.td.name) / "wiki"
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            G.main(["--out", str(cls.out), "--version", "0.0.0", "--date", "2026-01-01"])

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_the_build_has_every_page(self):
        names = {p.name for p in self.out.glob("*.md")}
        for n in ("Home.md", "_Sidebar.md", "_Footer.md"):
            self.assertIn(n, names)
        self.assertGreater(len(names), 100)

    def test_no_broken_internal_link_or_anchor_and_no_empty_page(self):
        bad = check_dir(self.out)
        self.assertEqual(bad, [], f"{len(bad)} broken links in the built GitHub wiki:\n" + "\n".join(bad[:80]))

    def test_the_checker_finds_what_it_claims(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            body = "words " * 20
            (d / "Home.md").write_text(f"# Home\n\n{body}\n[ok](Page-A) [ok2](Page-A#two-words) [bad](Nope) "
                                       f"[bad2](Page-A#nowhere) [site](https://hypnomix.bradfieldenterprises.org/wiki/#ghost) "
                                       f"[root](/wiki/x) `[code](Nope2)`\n", encoding="utf-8")
            (d / "Page-A.md").write_text(f"# Page A\n\n## Two *words*\n\n## Two words\n\n{body}\n[self](#two-words-1) [selfbad](#zzz)\n",
                                         encoding="utf-8")
            (d / "Empty.md").write_text("# E\n", encoding="utf-8")
            bad = check_dir(d, ids={"real"})
        joined = "\n".join(bad)
        self.assertIn("Home.md: link to a page that was not built: Nope", joined)
        self.assertIn("no heading or id #nowhere on Page-A.md", joined)
        self.assertIn("names no article: https://hypnomix.bradfieldenterprises.org/wiki/#ghost", joined)
        self.assertIn("root-relative link", joined)
        self.assertIn("Page-A.md: no heading or id #zzz", joined)
        self.assertIn("Empty.md: empty page", joined)
        self.assertNotIn("Nope2", joined)
        self.assertNotIn("#two-words ", joined + " ")
        self.assertNotIn("#two-words-1", joined)
        self.assertEqual(len(bad), 6, joined)

    def test_the_article_checker_finds_what_it_claims(self):
        arts = [{"id": "a", "title": "A", "html": "<p>" + "x " * 50 + '<a data-wiki="b" href="#">b</a>'
                 '<a data-wiki="zz" href="#">z</a><a data-jump="s1" href="#">j</a><a data-jump="nope" href="#">n</a>'
                 '<h2 id="s1">S</h2><img src="/wiki/assets/never-there.png"></p>'},
                {"id": "b", "title": "B", "html": "<p></p>"}]
        bad = "\n".join(check_articles(arts))
        self.assertIn("data-wiki names no article: zz", bad)
        self.assertIn("data-jump names no element of the article: nope", bad)
        self.assertIn("missing picture /wiki/assets/never-there.png", bad)
        self.assertIn("b: empty article", bad)
        self.assertNotIn(": b\n", bad + "\n")


def _main(argv):
    import argparse
    ap = argparse.ArgumentParser(description="Check a built GitHub wiki folder for broken internal links and anchors.")
    ap.add_argument("--check-dir", required=True)
    a = ap.parse_args(argv)
    bad = check_dir(Path(a.check_dir))
    for b in bad:
        print("::error::" + b if "GITHUB_ACTIONS" in __import__("os").environ else b)
    n = len(list(Path(a.check_dir).glob("*.md")))
    print(f"wiki link check: {n} pages, {len(bad)} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    if "--check-dir" in sys.argv:
        sys.exit(_main(sys.argv[1:]))
    unittest.main()
