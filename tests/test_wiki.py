"""The wiki: one set of article files for the app's Wiki tab and the website's /wiki/ page."""
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import wiki, wiki_build, wiki_md
from tests import _isolate
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ART = """<!--
title: The first pass
sub: scan · hear
no: lesson 3
group: Training
-->
<p>Run it &amp; read <a data-wiki="l4" href="#">the next one</a>.</p>
<div class="term" data-label="go"><pre><span class="p">$</span> hypnomix app</pre></div>
<figure class="shot"><video src="/wiki/assets/clip.mp4" controls></video></figure>
"""
ART2 = """<!--
title: Decide faster
group: Training
-->
<p>Second.</p>
"""
GUIDE = """---
title: Vocal Things
subtitle: doubles that sit
wiki_id: vocals-guide
teaser: Short.
---

# Vocal Things

Tight stacks are **expensive**, see [the site](https://example.com).

<!--toc-->

## Three ways in

| you have | use |
|---|---|
| files | `hypnomix vocalign` |

```bash
hypnomix vocalign "Lead.wav" "Double.wav"   # align the double
```

> Tip: under ~10 ms reads as one voice.

> Careful: the device is new.

- one
- two
  continued
"""
TEMPLATE = "<html><head><title>t</title></head><body><nav>site</nav><main><!--WIKI--></main></body></html>"


class WikiTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.src = self.root / "wiki"
        (self.src / "articles").mkdir(parents=True)
        (self.src / "assets").mkdir()
        (self.src / "articles" / "01-l3.html").write_text(ART, encoding="utf-8")
        (self.src / "articles" / "02-l4.html").write_text(ART2, encoding="utf-8")
        (self.src / "assets" / "clip.mp4").write_bytes(bytes(range(100)))
        self.home = self.root / "home"
        self.p = [mock.patch.object(wiki, "HERE", self.src), mock.patch.object(wiki, "HOME", self.home),
                  mock.patch.object(wiki, "checkout", lambda: (None, 100, []))]
        for x in self.p:
            x.start()
        wiki._CACHE.clear()
        wiki._LIVE.update(checked=time.time(), busy=False, error=None)      # no network in tests

    def tearDown(self):
        for x in self.p:
            x.stop()
        self._td.cleanup()

    def test_source_files(self):
        arts = wiki.local()
        self.assertEqual([a["id"] for a in arts], ["l3", "l4", "commands"])
        a = arts[0]
        self.assertEqual((a["title"], a["sub"], a["no"], a["group"]), ("The first pass", "scan · hear", "lesson 3", "Training"))
        self.assertTrue(a["html"].startswith("<p>Run it"))
        self.assertIn("Run it & read the next one", a["text"])
        self.assertEqual(a["url"], wiki.SITE + "/wiki/#l3")
        self.assertEqual(arts[1]["sub"], "")

    def test_server_and_media(self):
        code, body, _ = wiki.handle_get("/api/wiki", {})
        idx = json.loads(body)
        self.assertEqual([a["id"] for a in idx["articles"]], ["l3", "l4", "commands"])
        self.assertEqual(idx["about"]["source"], "this computer")
        self.assertNotIn("html", idx["articles"][0])
        a = json.loads(wiki.handle_get("/api/wiki/article", {"id": "l3"})[1])
        self.assertNotIn("file", a)
        self.assertEqual(wiki.handle_get("/api/wiki/article", {"id": "nope"})[0], 404)
        code, body, ctype, head = wiki.handle_get("/wiki/assets/clip.mp4", {}, {"Range": "bytes=10-19"})
        self.assertEqual((code, body, ctype, head["Content-Range"]), (206, bytes(range(10, 20)), "video/mp4", "bytes 10-19/100"))
        self.assertEqual(wiki.handle_get("/wiki/assets/clip.mp4", {}, {"Range": "bytes=-5"})[1], bytes(range(95, 100)))
        self.assertEqual(wiki.handle_get("/wiki/assets/clip.mp4", {}, {"Range": "bytes=200-"})[0], 416)
        self.assertEqual(wiki.handle_get("/wiki/assets/..%2Fx", {})[0], 404)
        self.assertIsNone(wiki.handle_get("/api/other", {}))

    def test_newer_site_copy_wins_unless_you_are_editing(self):
        live = {"commit_time": 200, "articles": [dict(wiki.local()[0], title="From the site")], "assets": []}
        (self.home / "wiki-live").mkdir(parents=True)
        (self.home / "wiki-live" / "articles.json").write_text(json.dumps(live), encoding="utf-8")
        arts, about = wiki.current()
        self.assertEqual((arts[0]["title"], about["source"]), ("From the site", "the website"))
        with mock.patch.object(wiki, "checkout", lambda: (Path("/x"), 100, ["a.html"])):    # unpublished edits
            arts, about = wiki.current()
            self.assertEqual((arts[0]["title"], about["source"]), ("The first pass", "this computer"))
        with mock.patch.object(wiki, "checkout", lambda: (None, 300, [])):                 # this copy is newer
            self.assertEqual(wiki.current()[1]["source"], "this computer")
        wiki.save_settings(live=False)                                                     # switched off
        self.assertEqual(wiki.current()[1]["source"], "this computer")

    def test_build_site(self):
        out = self.root / "site" / "wiki"
        tpl = self.root / "tpl.html"
        tpl.write_text(TEMPLATE, encoding="utf-8")
        with mock.patch.object(sys, "argv", ["x", "--template", str(tpl), "--out", str(out), "--src", str(self.src)]):
            wiki_build.main()
        page = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("<nav>site</nav><main>", page)
        self.assertIn('<article class="wa" id="l3"><div class="no">lesson 3</div><h2 class="wt">The first pass</h2>', page)
        self.assertIn('<a href="#l4">the next one</a>', page)            # links between articles stay on the page
        self.assertIn('<div class="term" data-label="go"><button class="copy">copy</button><pre>', page)
        self.assertIn('<a href="#l3">← The first pass</a>', page)
        data = json.loads((out / "articles.json").read_text(encoding="utf-8"))
        self.assertEqual([a["id"] for a in data["articles"]], ["l3", "l4", "commands"])
        self.assertEqual(data["assets"], ["clip.mp4"])
        self.assertNotIn("file", data["articles"][0])
        self.assertEqual((out / "assets" / "clip.mp4").read_bytes(), bytes(range(100)))

    def test_home_page_summaries(self):
        arts = wiki.local()
        arts[0]["teaser"] = "Short & sweet."
        page = self.root / "home.html"
        page.write_text("<p>top</p><!--wiki:l3-->OLD COPY<!--/wiki:l3--><!--wiki:gone-->keep<!--/wiki:gone--><p>end</p>", encoding="utf-8")
        changed, missing = wiki_build.refresh_page(page, arts)
        s = page.read_text(encoding="utf-8")
        self.assertTrue(changed)
        self.assertEqual(missing, ["gone"])
        self.assertNotIn("OLD COPY", s)
        self.assertIn("<!--wiki:l3--><div class=\"prose paper wiki-teaser\"><p>Short &amp; sweet.</p>", s)
        self.assertIn('<a href="/wiki/#l3">Read “The first pass” in the wiki →</a>', s)
        self.assertIn("<!--wiki:gone-->keep<!--/wiki:gone--><p>end</p>", s)
        self.assertEqual(wiki_build.refresh_page(page, arts), (False, ["gone"]))     # run again: nothing changes
        arts[0]["teaser"] = ""
        self.assertTrue(wiki_build.summary(arts[0]).startswith("Run it & read the next one"))
        faq = {"id": "faq", "title": "FAQ", "html": "<details><summary>Is it free?</summary><div><p>Yes.</p></div></details>"}
        self.assertEqual(wiki_build.faq_items(faq), [("Is it free?", "Yes.")])
        self.assertIn('"name": "Is it free?"', wiki_build.faq_jsonld([faq]))

    def test_guides_are_articles(self):
        gdir = self.src / "guides"
        gdir.mkdir()
        (gdir / "03-vocal-things.md").write_text(GUIDE, encoding="utf-8")
        (gdir / "99-commands.md").write_text("---\ntitle: Commands\n---\n# Commands\n", encoding="utf-8")   # generated: left out
        wiki._CACHE.clear()
        arts = wiki.local()
        self.assertEqual([a["id"] for a in arts], ["l3", "l4", "vocals-guide", "commands"])
        g = arts[2]
        self.assertEqual((g["group"], g["title"], g["sub"], g["no"], g["teaser"]),
                         ("Guides", "Vocal Things", "doubles that sit", "guide 3", "Short."))
        h = g["html"]
        self.assertNotIn("<h1", h)
        self.assertIn('<p class="lead">Tight stacks are <b>expensive</b>, see <a href="https://example.com" '
                      'target="_blank" rel="noopener">the site</a>.</p>', h)
        self.assertIn('<h3 class="sub-h" id="s-three-ways-in">Three ways in</h3>', h)
        self.assertIn("<td><code>hypnomix vocalign</code></td>", h)
        self.assertIn('<span class="p">$</span> hypnomix vocalign "Lead.wav" "Double.wav"'
                      '<span class="c">   # align the double</span>', h)
        self.assertIn('<p class="note-box">Tip: under ~10 ms reads as one voice.</p>', h)
        self.assertIn('<p class="warn-box">Careful: the device is new.</p>', h)
        self.assertIn("<ul><li>one</li><li>two continued</li></ul>", h)
        (self.src / "articles" / "03-vocals-guide.html").write_text("<!--\ntitle: Mine\n-->\n<p>x</p>", encoding="utf-8")
        wiki._CACHE.clear()
        self.assertEqual([a["title"] for a in wiki.local() if a["id"] == "vocals-guide"], ["Mine"])  # a file wins

    def test_command_reference_comes_from_the_code(self):
        from hypnomix import cli
        c = wiki_md.commands_article()
        names = [n for _, cmds in cli.GROUPS for n, _, _ in cmds]
        self.assertEqual((c["id"], c["group"], c.get("generated")), ("commands", "Reference", True))
        self.assertIn(f"all {len(names)} commands", c["sub"])
        for n in names:
            self.assertIn(f"<td><code>{n}</code></td>", c["html"])
        self.assertIn("commands", [a["id"] for a in wiki.local()])
        self.assertFalse(wiki.article("commands")["editable"])          # nothing to edit: change the code instead

    def test_docs_are_articles(self):
        ddir = self.src / "docs"
        (ddir / "guides").mkdir(parents=True)
        (ddir / "LIVE.md").write_text("# Working inside Live\n\nThe probe. See `docs/guides/03-x.md`.\n\n---\n\n## Limits\n\n- one\n    more\n", encoding="utf-8")
        (ddir / "guides" / "03-x.md").write_text("---\ntitle: X guide\n---\n# X\n\nBody.\n", encoding="utf-8")
        (self.src / "articles" / "05-live.html").write_text("<!--\ntitle: Taken\n-->\n<p>x</p>", encoding="utf-8")
        wiki._CACHE.clear()
        arts = wiki.local()
        self.assertEqual([a["id"] for a in arts], ["l3", "l4", "live", "x", "live-doc", "commands"])
        d = next(a for a in arts if a["id"] == "live-doc")                 # id taken by an article: -doc
        self.assertEqual((d["group"], d["title"], d["no"]), ("Docs", "Working inside Live", "docs/LIVE.md"))
        self.assertIn('<a data-wiki="x" href="#"><code>docs/guides/03-x.md</code></a>', d["html"])   # linked
        self.assertIn("<hr>", d["html"])
        self.assertIn("<ul><li>one more</li></ul>", d["html"])

    def test_section_links_scroll_within_the_article(self):
        h = wiki_md.to_html("# T\n\n1. [The workflow, at a glance](#1-the-workflow-at-a-glance)\n\n## 1. The workflow, at a glance\n\nText.\n")
        self.assertIn('<a href="#" data-jump="s-1-the-workflow-at-a-glance">The workflow, at a glance</a>', h)
        self.assertIn('<h3 class="sub-h" id="s-1-the-workflow-at-a-glance">1. The workflow, at a glance</h3>', h)

    def test_qa103_a_heading_said_twice_gets_its_own_id(self):
        h = wiki_md.to_html("# Changelog\n\n## 1.0.3\n\n### Fixed\n\nA.\n\n## 1.0.2\n\n### Fixed\n\nB.\n\n### Fixed\n\nC.\n")
        ids = re.findall(r'id="([^"]+)"', h)
        self.assertEqual(len(ids), len(set(ids)), ids)
        self.assertIn('id="s-fixed"', h)
        self.assertIn('id="s-fixed-1"', h)
        self.assertIn('id="s-fixed-2"', h)

    def test_qa103_wiki_search_puts_title_matches_first_and_enter_opens_the_best(self):
        """QA 1.0.3: 'install' listed 'The app and the Live device' first; 'reverb' + Enter opened 'What it is'."""
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        js = (Path(__file__).resolve().parents[1] / "hypnomix/app/wiki.js").read_text(encoding="utf-8")
        best = re.search(r"^function wikiBest\(.*?^\}", js, re.S | re.M).group(0)
        self.assertIn("wikiBest(rows)[0] || rows[0]", js)                    # Enter
        self.assertIn("wikiBest(rows)", js[js.index("function wikiList"):])   # the Best match section
        script = "var W = {q: process.argv[1]};" + best + """
        const rows = ['The app and the Live device', 'What it is', 'Install', 'Reverb sends', 'Installing plug-ins', 'Install']
          .map((t, i) => ({a: {id: 'a' + i, title: t}}));
        console.log(JSON.stringify(wikiBest(rows).map(r => r.a.id)));
        """
        run = lambda q: json.loads(subprocess.run([node, "-e", script, q], capture_output=True, text=True, check=True, encoding="utf-8", timeout=_timeouts.scaled(120)).stdout)
        self.assertEqual(run("install"), ["a2", "a5", "a4"])     # the same title (in list order: your DAW's first), then starts-with
        self.assertEqual(run("reverb"), ["a3"])
        self.assertEqual(run("   "), [])

    def test_skills_are_articles(self):
        sk = self.src / "skills" / "mix-engineer"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text("---\nname: mix-engineer\ndescription: Turn stems into a song. Use when someone hands over stems.\n---\n\n# Mix engineer\n\nSteps. Read `docs/LIVE.md`.\n", encoding="utf-8")
        wiki._CACHE.clear()
        k = next(a for a in wiki.local() if a["id"] == "skill-mix-engineer")
        self.assertEqual((k["group"], k["title"], k["no"], k["src"]),
                         ("AI: Claude Code skills and subagent", "Mix engineer", "skills/mix-engineer/SKILL.md", "skills/mix-engineer/SKILL.md"))
        self.assertEqual(k["sub"], "Turn stems into a song. Use when someone hands over stems.")
        self.assertEqual(k["teaser"], k["sub"])
        self.assertEqual(k["url"], wiki.SITE + "/wiki/#skill-mix-engineer")
        self.assertIn("<p class=\"lead\">Steps.", k["html"])
        ag = self.src / "agents"
        ag.mkdir()
        (ag / "hypnomix-scanner.md").write_text("---\nname: hypnomix-scanner\ndescription: Runs one scan group.\ntools: Bash, Read\n---\n\nYou run one part.\n", encoding="utf-8")
        wiki._CACHE.clear()
        arts = wiki.local()
        self.assertEqual([a["id"] for a in arts if a["group"] == "AI: Claude Code skills and subagent"], ["skill-mix-engineer", "agent-hypnomix-scanner"])
        g = arts[[a["id"] for a in arts].index("agent-hypnomix-scanner")]
        self.assertEqual((g["title"], g["sub"], g["src"]), ("Subagent: hypnomix-scanner", "Runs one scan group.", "agents/hypnomix-scanner.md"))
        self.assertIn("Tools it may use: <b>Bash, Read</b>", g["html"])

    def test_links_between_files(self):
        arts = [{"id": "app-doc", "src": "docs/APP.md", "html": ""},
                {"id": "readme", "src": "README.md",
                 "html": '<p><a href="docs/APP.md">the app</a>, <a href="GUIDE.md#x">guide</a>, <code>docs/APP.md</code>, '
                         '<a href="https://example.com/a.md">web</a></p>'}]
        h = wiki_md.link_files(arts)[1]["html"]
        self.assertIn('<a data-wiki="app-doc" href="#">the app</a>', h)
        self.assertIn(f'<a href="{wiki_md.REPO}GUIDE.md#x" target="_blank" rel="noopener">guide</a>', h)
        self.assertIn('<a data-wiki="app-doc" href="#"><code>docs/APP.md</code></a>', h)
        self.assertIn('<a href="https://example.com/a.md">web</a>', h)

    def test_every_doc_ships_with_the_app(self):
        """Each docs/*.md is listed in pyproject.toml, so an installed hypnomix has the same wiki."""
        root = Path(wiki.__file__).resolve().parents[2]
        toml = (root / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('"skills" = "hypnomix/app/wiki/skills"', toml)
        self.assertIn('"agents" = "hypnomix/app/wiki/agents"', toml)
        for n in wiki_md.ROOT_FILES:
            self.assertIn(f'"{n}" = "hypnomix/app/wiki/docs/{n}"', toml)
        for f in sorted(f for f in (root / "docs").glob("[A-Z]*.md") if f.name[0].isupper()):
            self.assertIn(f'"docs/{f.name}" = "hypnomix/app/wiki/docs/{f.name}"', toml,
                          f"add docs/{f.name} to [tool.hatch.build.targets.wheel.force-include]")

    def test_every_command_has_an_article(self):
        """Keep the wiki current: a new command needs a hand-written article (a guide, a doc, README...) that
        shows how to use it, not only its line in the generated command reference."""
        import re
        from hypnomix import cli
        wiki._CACHE.clear()
        with mock.patch.object(wiki, "HERE", Path(wiki.__file__).with_name("wiki")):
            text = " ".join(a["html"] for a in wiki.local() if not a.get("generated"))
        missing = [n for _, cmds in cli.GROUPS for n, _, _ in cmds
                   if not re.search(r"hypnomix " + re.escape(n) + r"\b|<code>" + re.escape(n) + r"</code>", text)]
        self.assertEqual(missing, [], "document these commands in docs/guides/, docs/ or README.md")

    def test_every_top_level_document_is_in_the_wiki(self):
        root = Path(wiki.__file__).resolve().parents[2]
        self.assertEqual(sorted(f.name for f in root.glob("*.md")), sorted(wiki_md.ROOT_FILES),
                         "add the new file to wiki_md.ROOT_FILES and to pyproject.toml's force-include")

    def test_whole_articles_on_other_pages(self):
        page = self.root / "home.html"
        page.write_text("<section id=\"l3\"><h2>x</h2><!--wiki-full:l3-->OLD<!--/wiki-full:l3--><div class=\"demo\">keep</div></section>", encoding="utf-8")
        changed, missing = wiki_build.refresh_page(page, wiki.local())
        s = page.read_text(encoding="utf-8")
        self.assertTrue(changed)
        self.assertNotIn("OLD", s)
        self.assertIn('<a href="/wiki/#l4">the next one</a>', s)                         # wiki links go to the wiki
        self.assertIn('<div class="term" data-label="go"><button class="copy">copy</button><pre>', s)
        self.assertIn('<!--/wiki-full:l3--><div class="demo">keep</div>', s)             # the rest stays
        self.assertEqual(wiki_build.refresh_page(page, wiki.local())[0], False)

    def test_command_count_on_other_pages(self):
        page = self.root / "home.html"
        page.write_text("<p>all <!--wiki:commands-count-->83<!--/wiki:commands-count--> commands</p>", encoding="utf-8")
        arts = wiki.local()
        n = re.search(r"all (\d+) commands", next(a for a in arts if a["id"] == "commands")["sub"]).group(1)
        wiki_build.refresh_page(page, arts)
        self.assertIn(f"all <!--wiki:commands-count-->{n}<!--/wiki:commands-count--> commands", page.read_text(encoding="utf-8"))

    def test_shipped_wiki_is_complete(self):
        """The wiki that ships with the app: every image or video an article uses is there, and nothing extra."""
        import re
        real = Path(wiki.__file__).with_name("wiki")
        arts = [wiki.parse(f) for f in sorted((real / "articles").glob("*.html"))]
        guides = [wiki_md.article(f) for f in wiki.guide_files(real)]
        self.assertGreaterEqual(len(guides), 8)
        self.assertIn("reaper", [g["id"] for g in guides])               # guide 8 keeps the REAPER article's id
        arts += guides
        self.assertGreaterEqual(len(arts), 20)
        self.assertEqual(len({a["id"] for a in arts}), len(arts))
        used = {m for a in arts for m in re.findall(r'/wiki/assets/([^"]+)"', a["html"])}
        self.assertEqual(used, {p.name for p in (real / "assets").iterdir()})
        from hypnomix.app import teacher
        ids = {a["id"] for a in arts} | {a["id"] for a in teacher.wiki_all()}          # the teacher-mode articles are generated
        for a in arts:
            for target in re.findall(r'data-wiki="([^"]+)"', a["html"]):
                self.assertIn(target, ids, f"{a['id']} links to a missing article {target}")


class Organised(unittest.TestCase):
    """The wiki is organised by DAW, then by how you connect an AI, then courses, guides and reference."""
    def test_groups_in_order_and_placed(self):
        from hypnomix.app import wiki as W
        arts = W.local()
        groups = list(dict.fromkeys(a["group"] for a in arts))
        known = [g for g in W.GROUP_ORDER if g in groups]
        self.assertEqual([g for g in groups if g in W.GROUP_ORDER], known)          # each group once, in order
        self.assertEqual(groups[0], "Start here")
        by = {a["id"]: a["group"] for a in arts}
        self.assertEqual(by["reaper"], W.DAW_REAPER)
        self.assertEqual(by["inside-live"], W.DAW_LIVE)
        self.assertEqual(by["ardour"], W.DAW_ARDOUR)
        self.assertEqual(by["other-daws"], W.DAW_OTHER)
        self.assertEqual(by["assistant"], W.AI_KEY)
        self.assertEqual(by["agents"], W.AI_AGENT)
        self.assertEqual(by["local"], W.AI_LOCAL)
        self.assertEqual(by["agents-doc"], W.AI_AGENT)

    def test_unknown_group_stays_with_the_article_before_it(self):
        from hypnomix.app import wiki as W
        arts = [dict(id="t", group="Training"), dict(id="x", group="Something new"), dict(id="s", group="Start here")]
        self.assertEqual([a["id"] for a in W.organise(arts)], ["s", "t", "x"])


class Harmless(unittest.TestCase):
    """The articles are shown inside the app's own page, so every one is cleaned on its way to the browser."""

    ATTACKS = [
        '<img src=x onerror="fetch(\'/api/tool\',{method:\'POST\'})">',
        '<IMG SRC=x OnErRoR=alert(1)>',
        '<a href="javascript:alert(1)">x</a>', '<a href="JaVaScRiPt:alert(1)">x</a>',
        '<a href=" \tjava\nscript:alert(1)">x</a>', '<a href="java&#x09;script:alert(1)">x</a>',
        '<a href="&#106;avascript:alert(1)">x</a>', '<a href="javascript&colon;alert(1)">x</a>',
        '<a href="data:text/html,<script>alert(1)</script>">x</a>', '<a href="vbscript:x">x</a>',
        '<img src="data:image/svg+xml,<svg onload=alert(1)>">',
        '<svg onload=alert(1)><p>in</p></svg>', '<svg><script>alert(1)</script></svg>',
        '<svg><style><img src=x onerror=alert(1)></style></svg>', '<math><mi xlink:href="javascript:alert(1)">x</mi></math>',
        '<script>alert(1)</script>', '<scr<script>ipt>alert(1)</scr</script>ipt>', '<script src=//evil.example/x.js></script>',
        '<iframe src="javascript:alert(1)"></iframe>', '<iframe srcdoc="<script>alert(1)</script>"></iframe>',
        '<object data="x.swf"></object>', '<embed src="x.swf">', '<link rel=stylesheet href=//evil.example/x.css>',
        '<meta http-equiv="refresh" content="0;url=//evil.example">', '<base href="//evil.example/">',
        '<form action="//evil.example"><input name=a><button>go</button></form>',
        '<p style="background:url(javascript:alert(1))" onclick="alert(1)">t</p>', '<div onmouseover=alert(1)>t</div>',
        '<video src=x onloadstart=alert(1) poster="javascript:alert(1)"></video>',
        '<video><source src="javascript:alert(1)" onerror=alert(1)></video>',
        '<details open ontoggle=alert(1)>x</details>', '<body onload=alert(1)>t</body>',
        '<noscript><p title="</noscript><img src=x onerror=alert(1)>"></noscript>',
        '<a href="//evil.example/x">x</a>', '<a href="/\\evil.example/x">x</a>',
        '<b><i>unclosed <p onclick=alert(1)>', '<<img src=x onerror=alert(1)>', '<img src=x onerror=alert(1)//',
        '<a data-upd="install" data-pick="source:set" data-wart="x">x</a>', '<tr class="cmd" data-tool="scan"><td>x</td></tr>',
    ]
    BAD = re.compile(r"on[a-z]+\s*=|javascript:|vbscript:|data:text|srcdoc|<script|<style|<iframe|<svg|<math|<object|<embed|<form|"
                     r"<input|<link|<meta|<base|style\s*=|data-upd|data-pick|data-tool|//evil", re.I)

    def test_attack_strings_lose_everything_dangerous(self):
        # Only markup is judged: every "<" and ">" in text is escaped, so a real tag is exactly what this finds, and the words
        # of a tag that was cut off at the end of the text are inert. Python's html.parser keeps such words as text in some
        # releases ('&lt;img src=x onerror=alert(1)//') and drops them in others (''): neither is dangerous.
        tag = re.compile(r"<[^>]*>")
        for s in self.ATTACKS:
            for wrapped in (s, "<p>before</p>" + s + "<p>after</p>", f'<div class="a">{s}</div>'):
                out = wiki.sanitize_html(wrapped)
                self.assertIsNone(self.BAD.search(" ".join(tag.findall(out))), (wrapped, out))
                self.assertNotIn("<", tag.sub("", out), (wrapped, out))                           # and no "<" is left outside a tag
            twice = wiki.sanitize_html(wiki.sanitize_html(s))
            self.assertIsNone(self.BAD.search(" ".join(tag.findall(twice))), s)                  # and cleaning twice is stable
            self.assertNotIn("<", tag.sub("", twice), s)

    def test_what_is_kept(self):
        out = wiki.sanitize_html('<p class="lead" style="x" onclick="y">A <a href="https://example.com/a?b=1&amp;c=2" target="_blank">link</a> '
                                 'and <a href="/wiki/#x">rel</a> <a href="#top" data-jump="s-top">jump</a> '
                                 '<a href="mailto:a@b.example">mail</a></p><img src="/wiki/assets/a.png" alt="pic" width="400">'
                                 '<video src="/wiki/assets/c.mp4" controls muted loop playsinline preload="metadata"></video>')
        self.assertEqual(out, '<p class="lead">A <a href="https://example.com/a?b=1&amp;c=2" target="_blank" rel="noopener">link</a> '
                              'and <a href="/wiki/#x">rel</a> <a href="#top" data-jump="s-top">jump</a> '
                              '<a href="mailto:a@b.example">mail</a></p><img src="/wiki/assets/a.png" alt="pic" width="400">'
                              '<video src="/wiki/assets/c.mp4" controls muted loop playsinline preload="metadata"></video>')
        self.assertEqual(wiki.sanitize_html("<p>a &amp; b &lt;script&gt;alert(1)&lt;/script&gt;</p>"),
                         "<p>a &amp; b &lt;script&gt;alert(1)&lt;/script&gt;</p>")                 # words are never turned into tags
        self.assertEqual(wiki.sanitize_html("<div><p>open <b>bold"), "<div><p>open <b>bold</b></p></div>")
        self.assertEqual(wiki.sanitize_html("<p>x</p><script>alert(1)</script>y"), "<p>x</p>y")
        self.assertEqual(wiki.sanitize_html(None), "")

    @staticmethod
    def _shape(html):
        """What an article says to the reader: its start tags with attributes, and its words."""
        from html.parser import HTMLParser
        tags, words = [], []

        class P(HTMLParser):
            def handle_starttag(s, tag, attrs):
                tags.append((tag, tuple(sorted((k, v or "") for k, v in attrs))))

            def handle_data(s, d):
                words.append(d)
        p = P(convert_charrefs=True)
        p.feed(html)
        p.close()
        return tags, re.sub(r"\s+", " ", "".join(words)).strip()

    def test_cleaning_loses_nothing_the_shipped_articles_need(self):
        wiki._CACHE.clear()
        arts = wiki.local()                               # the article files, guides, docs, skills, commands, teacher courses
        self.assertGreater(len(arts), 40)
        for a in arts:
            before, after = self._shape(a["html"]), self._shape(wiki.sanitize_html(a["html"]))
            self.assertEqual(before[0], after[0], f"a tag or attribute was lost in '{a['id']}'")
            self.assertEqual(before[1], after[1], f"words were lost in '{a['id']}'")

    def test_every_article_goes_through_the_cleaner(self):
        poisoned = {"commit_time": 2_000_000_000, "assets": "x", "articles": [
            {"id": "evil", "group": "Training", "title": "T", "html": '<p onclick="x">a</p><img src=x onerror=alert(1)><script>alert(1)</script>',
             "url": "javascript:alert(1)", "file": "/etc/passwd"}, "not an article", {"no": "id"}, {"id": 5}]}
        with tempfile.TemporaryDirectory() as td, mock.patch.object(wiki, "HOME", Path(td)), \
                mock.patch.object(wiki, "checkout", lambda: (None, 100, [])):
            wiki._CACHE.clear()
            wiki._LIVE.update(checked=time.time(), busy=False, error=None)
            f = Path(td) / "wiki-live" / "articles.json"
            f.parent.mkdir()
            f.write_text(json.dumps(poisoned), encoding="utf-8")
            a = wiki.article("evil")
            self.assertEqual(a["html"], '<p>a</p><img src="x">')
            self.assertEqual(a["url"], wiki.SITE + "/wiki/#evil")
            self.assertNotIn("file", a)
            self.assertEqual([x["id"] for x in wiki.index()["articles"]], ["evil"])
            self.assertEqual(wiki.live()["assets"], [])                                      # a string where a list belongs
            f.write_text("[1, 2]", encoding="utf-8")                                                           # not even the right shape
            self.assertIsNone(wiki.live())
            self.assertEqual(wiki.current()[1]["source"], "this computer")
        wiki._CACHE.clear()
        a = json.loads(wiki.handle_get("/api/wiki/article", {"id": wiki.local()[0]["id"]})[1])   # this computer's own copy, too
        self.assertNotIn("<script", a["html"])

    def test_the_browsers_second_layer_uses_the_same_lists(self):
        js = (Path(wiki.__file__).with_name("wiki.js")).read_text(encoding="utf-8")
        lit = lambda name: re.search(r"const %s = '([^']*)'\.split\(' '\)" % name, js).group(1).split()
        self.assertEqual(lit("CLEAN_TAGS"), wiki.CLEAN_TAGS)
        self.assertEqual(lit("CLEAN_DROP"), wiki.CLEAN_DROP)
        block = re.search(r"const CLEAN_ATTRS = \{(.*?)\};", js, re.S).group(1)
        attrs = {k.strip("' "): v.split() for k, v in re.findall(r"('\*'|\w+): '([^']*)'", block)}
        self.assertEqual(attrs, {k: v.split() for k, v in wiki.CLEAN_ATTRS.items()})
        self.assertIn("wikiClean(a.html)", js)                                              # and it is what fills the page
        self.assertEqual(set(re.search(r"const CLEAN_BOOL = \[(.*?)\]", js).group(1).replace("'", "").replace(" ", "").split(",")), wiki._BOOL)
        self.assertEqual(lit("CLEAN_CLASSES"), wiki.CLEAN_CLASSES)

    def test_an_article_cannot_reach_the_apps_own_click_handlers(self):
        """The reviewer's case: <tr class="cmd" data-jump=...> in a poisoned article, clicked, posted with the page's token."""
        out = wiki.sanitize_html('<table><tr class="cmd primary tab" data-jump="FIND-1" data-id="x" data-d="approve"><td>click</td></tr></table>'
                                 '<div data-jump="s-a" data-wiki="x">d</div><p class="lead cmd">p</p><span class="primary">Install and restart</span>')
        self.assertEqual(out, '<table><tr><td>click</td></tr></table><div>d</div><p class="lead">p</p><span>Install and restart</span>')
        self.assertEqual(wiki.sanitize_html('<a href="#" data-jump="s-a" data-wiki="x" class="cmd">j</a>'),
                         '<a href="#" data-jump="s-a" data-wiki="x">j</a>')                    # a link may still jump inside its article
        from hypnomix.app import ui
        self.assertIn("b.closest('.wa')", ui.PAGE)                                              # and the page's handler ignores anything inside one
        for cls in ("cmd", "primary", "tab", "live", "brand", "spin", "card"):
            self.assertNotIn(cls, wiki.CLEAN_CLASSES)
        js = (Path(wiki.__file__).with_name("wiki.js")).read_text(encoding="utf-8")
        self.assertIn("a: 'href target rel data-jump data-wiki'", js)

    def test_a_site_file_with_odd_numbers_or_shapes_never_takes_the_wiki_down(self):
        """The reviewer's case: the literal JSON token Infinity made int() raise OverflowError and the routes dropped the connection."""
        def good(**kw):
            return json.dumps({"articles": [{"id": "a", "title": "t", "html": "<p>x</p>"}], **kw})
        cases = ['{"commit_time": Infinity, "articles": [{"id":"a","title":"t","html":"<p>x</p>"}]}',
                 '{"commit_time": -Infinity, "articles": [{"id":"a","title":"t","html":"<p>x</p>"}]}',
                 '{"commit_time": NaN, "articles": [{"id":"a","title":"t","html":"<p>x</p>"}]}',
                 '{"commit_time": 1e999, "articles": [{"id":"a","title":"t","html":"<p>x</p>"}]}',
                 good(commit_time=10 ** 40), good(commit_time="9" * 5000), good(commit_time=[1]), good(commit_time={"a": 1}),
                 good(commit_time=True), good(assets=[1, None, {"a": 1}]),
                 '{"articles": [{"id":"a","html":"<p>x</p>"}, 5, null, [], {"id": []}], "commit_time": 1.5e300}']
        for raw in cases:
            with tempfile.TemporaryDirectory() as td, mock.patch.object(wiki, "HOME", Path(td)), \
                    mock.patch.object(wiki, "checkout", lambda: (None, 100, [])):
                wiki._CACHE.clear()
                wiki._LIVE.update(checked=time.time(), busy=False, error=None)
                f = Path(td) / "wiki-live" / "articles.json"
                f.parent.mkdir()
                f.write_text(raw, encoding="utf-8")
                lv = wiki.live()
                self.assertIsNotNone(lv, raw[:60])
                self.assertLessEqual(lv["commit_time"], 1, raw[:60])                          # never a time that could outrank this computer's copy
                code, body, _ = wiki.handle_get("/api/wiki", {})
                self.assertEqual(code, 200, raw[:60])
                self.assertEqual(wiki.handle_get("/api/wiki/article", {"id": wiki.local()[0]["id"]})[0], 200)
        self.assertEqual(wiki._int(float("inf")), 0)
        self.assertEqual(wiki._int(float("nan")), 0)
        self.assertEqual(wiki._int(3.9), 3)
        with mock.patch.object(wiki, "_live_file", side_effect=RuntimeError("odd")):          # anything else that goes wrong: no copy, no crash
            self.assertIsNone(wiki.live())
            self.assertEqual(wiki.current()[1]["source"], "this computer")

    def test_hostile_markup_costs_little_and_is_cleaned_once(self):
        t = time.time()
        for hostile in ("<" * 5_000_000, "<div>" * 1_000_000, "<table><tr><td>" * 333_333, "<!--" * 400_000, "&" * 3_000_000):
            out = wiki.sanitize_html(hostile)
            self.assertLessEqual(len(out), 5 * wiki.HTML_MAX, hostile[:12])                  # the output is bounded, too (a "<" becomes "&lt;")
        self.assertLess(time.time() - t, 25)
        deep = wiki.sanitize_html("<div>" * (wiki.MAX_DEPTH + 50) + "words")                 # nested past any real page: words only
        self.assertNotIn("<div", deep)
        self.assertIn("words", deep)
        self.assertEqual(wiki.tidy({"id": "a", "html": "x" * (wiki.HTML_MAX + 5)})["html"], "x" * wiki.HTML_MAX)
        wiki._CLEANED.clear()
        with mock.patch.object(wiki, "sanitize_html", wraps=wiki.sanitize_html) as sh:
            for _ in range(5):
                self.assertEqual(wiki.cleaned("<p onclick=x>a</p>"), "<p>a</p>")
            self.assertEqual(sh.call_count, 1)
            wiki.cleaned("<p>b</p>")
            self.assertEqual(sh.call_count, 2)
        self.assertEqual(wiki.cleaned(None), "")

    def test_no_dropped_tag_is_also_allowed(self):
        self.assertEqual(set(wiki.CLEAN_TAGS) & set(wiki.CLEAN_DROP), set())
        for t in ("script", "style", "iframe", "object", "embed", "link", "meta", "base", "form", "input", "svg", "math"):
            self.assertIn(t, wiki.CLEAN_DROP)


class Files(unittest.TestCase):
    """Pictures and videos from the website: only kinds the app shows, size capped; what is kept is private."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        (self.root / "src" / "assets").mkdir(parents=True)
        for n, b in (("p.png", b"\x89PNG"), ("x.html", b"<script>alert(1)</script>"), ("d.svg", b"<svg onload=alert(1)/>"),
                     ("v.mp4", bytes(range(100)))):
            (self.root / "src" / "assets" / n).write_bytes(b)
        self.p = [mock.patch.object(wiki, "HERE", self.root / "src"), mock.patch.object(wiki, "HOME", self.root / "home")]
        for x in self.p:
            x.start()
        wiki._LIVE.update(checked=time.time(), busy=False, error=None)

    def tearDown(self):
        for x in self.p:
            x.stop()
        self._td.cleanup()

    def test_only_pictures_video_and_sound_are_served_as_what_they_are(self):
        for name, ctype in (("p.png", "image/png"), ("v.mp4", "video/mp4")):
            code, body, t, head = wiki.asset(name)
            self.assertEqual((code, t), (200, ctype))
            self.assertNotIn("Content-Disposition", head)
        for name in ("x.html", "d.svg"):                           # a page or a drawing from the site never runs in the app
            code, body, t, head = wiki.asset(name)
            self.assertEqual((code, t, head["Content-Disposition"]), (200, "application/octet-stream", "attachment"))
        self.assertEqual(wiki._kind("a.HTML"), None)
        self.assertEqual(wiki._kind("a.WAV"), "audio/wav")
        self.assertEqual(wiki.asset("v.mp4", "bytes=10-19")[1], bytes(range(10, 20)))              # ranges still work

    class _Resp:
        def __init__(self, data, length=None):
            self.data, self.pos, self.headers = data, 0, {"Content-Length": str(len(data) if length is None else length)}

        def read(self, n=-1):
            n = len(self.data) - self.pos if n is None or n < 0 else n
            out = self.data[self.pos:self.pos + n]
            self.pos += len(out)
            return out

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _site(self, assets):
        (self.root / "home" / "wiki-live").mkdir(parents=True)
        (self.root / "home" / "wiki-live" / "articles.json").write_text(json.dumps({"commit_time": 1, "articles": [], "assets": assets}), encoding="utf-8")

    @_isolate.POSIX_MODES
    def test_a_fetched_file_is_capped_and_kept_private(self):
        self._site(["new.png", "huge.png", "liar.png", "page.html"])
        with mock.patch.object(wiki, "ASSET_MAX", 1000), mock.patch("urllib.request.urlopen") as uo:
            uo.return_value = self._Resp(b"x" * 500)
            code, body, t, head = wiki.asset("new.png")
            self.assertEqual((code, len(body), t), (200, 500, "image/png"))
            self.assertEqual((self.root / "home" / "wiki-live" / "assets" / "new.png").stat().st_mode & 0o777, 0o600)
            uo.return_value = self._Resp(b"x" * 2000, length=10)               # says it is small, is not
            self.assertEqual(wiki.asset("liar.png")[0], 404)
            uo.return_value = self._Resp(b"x" * 20, length=5000)               # says it is big
            self.assertEqual(wiki.asset("huge.png")[0], 404)
            uo.reset_mock()
            self.assertEqual(wiki.asset("page.html")[0], 404)                   # a kind the app never shows is not even fetched
            uo.assert_not_called()
        left = [p.name for p in (self.root / "home" / "wiki-live" / "assets").iterdir()]
        self.assertEqual(left, ["new.png"])                                     # nothing half-written is left behind

    @_isolate.POSIX_MODES
    def test_settings_and_the_site_copy_are_private(self):
        wiki.save_settings(live=True)
        self.assertEqual((self.root / "home" / "wiki.json").stat().st_mode & 0o777, 0o600)
        (self.root / "home" / "wiki.json").chmod(0o644)                         # a file from an older version
        wiki.save_settings(live=False)
        self.assertEqual((self.root / "home" / "wiki.json").stat().st_mode & 0o777, 0o600)
        wiki.save_settings(live=True)
        body = json.dumps({"commit_time": 5, "articles": [{"id": "a", "html": "<p>x</p>"}], "assets": []}).encode()
        with mock.patch("urllib.request.urlopen", return_value=self._Resp(body)):
            wiki._LIVE["checked"] = 0
            wiki.refresh_live(force=True)
            for _ in range(100):
                if not wiki._LIVE["busy"]:
                    break
                time.sleep(0.05)
        f = self.root / "home" / "wiki-live" / "articles.json"
        self.assertEqual((f.stat().st_mode & 0o777, wiki._LIVE["error"]), (0o600, None))
        big = b"{" + b" " * (wiki.LIVE_MAX + 10)                                # the list from the site is read up to a limit
        with mock.patch("urllib.request.urlopen", return_value=self._Resp(big)):
            wiki.refresh_live(force=True)
            for _ in range(100):
                if not wiki._LIVE["busy"]:
                    break
                time.sleep(0.05)
        self.assertIn("larger", wiki._LIVE["error"] or "")


class LiveSafeguards(unittest.TestCase):
    """The three `hypnomix live` safeguards (hypnomix/live/osc.py: tid() and restore()) are in the wiki where the commands are shown."""

    def text(self, name):
        html = (wiki.HERE / "articles" / name).read_text(encoding="utf-8")
        return " ".join(re.sub(r"<[^>]+>", " ", html).split())

    def test_the_recipe_for_the_open_set_says_all_three(self):
        t = self.text("21-use.html")
        recipe = t[t.index("5 · Hands on your open set"):t.index("6 · Recording a part")]
        for said in ("hypnomix live snapshot", "hypnomix live restore", "hypnomix live tracks",
                     "Two tracks with the same name:", "gives their numbers, and changes nothing",
                     "master is always the Master track", 'also named "Master"',
                     "A restore carries on past a deleted track:", "the tracks it left alone are listed at the end",
                     "remembers each track by its position in the set"):
            self.assertIn(said, recipe)

    def test_the_faq_answer_about_a_live_set_says_them_too(self):
        t = self.text("28-faq.html")
        answer = t[t.index("Will it mess up my Live set?"):]
        answer = answer[:answer.index("protected.") + 400]
        for said in ("never guesses which track you meant", "asks for the track's number", "always means the Master track",
                     "skips a track you have deleted since and puts the rest back"):
            self.assertIn(said, answer)

    def test_what_the_wiki_says_is_what_the_code_does(self):
        """Held to the source of hypnomix/live/osc.py, so the article and the command cannot drift apart unnoticed."""
        src = (Path(__file__).resolve().parents[1] / "hypnomix" / "live" / "osc.py").read_text(encoding="utf-8")
        self.assertIn("tracks are named {track!r}: use the number instead", src)
        self.assertRegex(src, r'if t == "master":[^\n]*\n\s+return MASTER')
        self.assertIn("left alone, not in this set any more", src)
        self.assertIn("self.restore_skipped.append(name)", src)


class WikiQA(unittest.TestCase):
    def test_m5_mastering_lesson7_link_uses_data_wiki(self):
        """m5: lesson 7 link in 13-l12.html uses data-wiki="l7", not href="#l7"."""
        root = Path(__file__).resolve().parents[1]
        html_text = (root / "hypnomix/app/wiki/articles/13-l12.html").read_text(encoding="utf-8")
        self.assertNotIn('href="#l7"', html_text)
        self.assertIn('data-wiki="l7"', html_text)
        self.assertTrue((root / "hypnomix/app/wiki/articles/08-l7.html").is_file())

    def test_m6_link_files_rewrites_article_html_paths(self):
        """m6: ../hypnomix/app/wiki/articles/18-daw-tour.html becomes data-wiki="daw-tour"."""
        arts = [
            {"id": "daw-tour", "html": "<p>tour</p>"},
            {"id": "app", "src": "docs/APP.md",
             "html": '<p>Wiki: <a href="../hypnomix/app/wiki/articles/18-daw-tour.html">A guided tour</a>.</p>'},
        ]
        out = {a["id"]: a["html"] for a in wiki_md.link_files(arts)}
        self.assertIn('data-wiki="daw-tour"', out["app"])
        self.assertNotIn("18-daw-tour.html", out["app"])

    def test_m7_wiki_js_pushes_history_and_handles_popstate(self):
        """m7: wiki.js pushes #wiki/<id> and handles popstate/hashchange."""
        js = (Path(__file__).resolve().parents[1] / "hypnomix/app/wiki.js").read_text(encoding="utf-8")
        self.assertIn("pushState", js)
        self.assertIn("popstate", js)
        self.assertIn("#wiki/", js)
        opener = js[js.index("function wikiOpen"):js.index("function wikiFromHash")]
        self.assertIn("replaceState", opener)   # the article on screen before the first link gets an address, so Back returns to it

    def test_c5_bold_with_asterisk_inside_renders_without_literal_stars(self):
        """c5: bold wrapping Lead*,Harm* renders as <b>...</b> without literal **."""
        line = '**`hypnomix versions --stems DIR --vocals "Lead*,Harm*" [--mix MIX.wav]`**'
        rendered = wiki_md.inline(line)
        self.assertNotIn("**", rendered)
        self.assertIn("<b><code>hypnomix versions", rendered)

    def test_c6_copy_strips_prompt_space_and_keeps_indentation(self):
        """c6: wikiCopyText strips the single space after .p prompt without eating indentation."""
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        js = (Path(__file__).resolve().parents[1] / "hypnomix/app/wiki.js").read_text(encoding="utf-8")
        # Extract wikiCopyText and run it on synthetic childNodes
        script = f"""
        const src = {json.dumps(js)};
        const m = src.match(/function wikiCopyText\\(pre\\) \\{{[\\s\\S]*?\\n\\}}/);
        if (!m) {{ console.error('missing wikiCopyText'); process.exit(2); }}
        eval(m[0]);
        const p = () => ({{ classList: {{ contains: c => c === 'p' }}, textContent: '$' }});
        const t = s => ({{ textContent: s }});
        const pre1 = {{ childNodes: [p(), t(' hypnomix tonal build\\n'), p(), t(' hypnomix master')] }};
        const out1 = wikiCopyText(pre1);
        if (out1 !== 'hypnomix tonal build\\nhypnomix master') {{ console.error('out1:', JSON.stringify(out1)); process.exit(1); }}
        const pre2 = {{ childNodes: [t('line1\\n  indented\\n    more')] }};
        const out2 = wikiCopyText(pre2);
        if (out2 !== 'line1\\n  indented\\n    more') {{ console.error('out2:', JSON.stringify(out2)); process.exit(1); }}
        """
        r = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_wiki_hash_cleared_on_tab_leave_and_shared_link_opens_article(self):
        """Leaving Wiki clears #wiki/<id> so reload still auto-opens teacher mode; a shared #wiki/<id> opens that article."""
        from hypnomix.app import ui
        go_fn = ui.PAGE[ui.PAGE.index("function go("):ui.PAGE.index("// Keep the keyboard")]
        self.assertIn("h.startsWith('#wiki/')", go_fn)
        self.assertIn("view === 'wiki'", go_fn)
        from_hash = ui.PAGE[ui.PAGE.index("function fromHash("):ui.PAGE.index("window.addEventListener('hashchange'")]
        self.assertIn("v.startsWith('wiki/')", from_hash)
        self.assertIn("wikiOpen(", from_hash)
        start_fn = ui.PAGE[ui.PAGE.index("function start("):ui.PAGE.index("document.addEventListener('DOMContentLoaded'")]
        self.assertIn("location.hash.slice(1).startsWith('wiki/')", start_fn)

    def test_wiki_hash_round_trip_in_node(self):
        """QA follow-up, run: read an article then leave the Wiki and the address has no #wiki/ (so the teacher-mode
        auto-open on the next load is not blocked); a shared #wiki/<id> opens that article even when the last screen was a
        review; Back between articles draws the article once (popstate, then hashchange)."""
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        from hypnomix.app import ui
        root = Path(__file__).resolve().parents[1]
        wjs = (root / "hypnomix/app/wiki.js").read_text(encoding="utf-8")
        teach = (root / "hypnomix/app/teacher.js").read_text(encoding="utf-8")

        def fn(src, name):
            m = re.search(r"^function " + name + r"\(.*?^\}", src, re.S | re.M)
            self.assertIsNotNone(m, name)
            return m.group(0)
        self.assertIn("const linked = !!location.hash;", teach)     # the auto-open rule this test leans on
        code = "\n".join([fn(ui.PAGE, "go"), fn(ui.PAGE, "fromHash"), fn(ui.PAGE, "start"),
                          fn(wjs, "wikiOpen"), fn(wjs, "wikiFromHash")])
        script = """
        var hash = '', renders = 0, reviewed = false, nav = {}, DAW_MODE = false;
        var location = { get hash() { return hash; }, pathname: '/', search: '' };
        var setUrl = function (s, t, u) { hash = u.indexOf('#') >= 0 ? u.slice(u.indexOf('#')) : ''; };
        var history = { replaceState: setUrl, pushState: setUrl };
        var S = {view: 'home'}, W = {id: null};
        var render = function () { renders++; return Promise.resolve(); };
        var saveNav = function () {}, showMsg = function () {}, headerHeight = function () {}, openTool = function () {};
        var openReview = function () { reviewed = true; return Promise.resolve(); };
        var LS = { get: function () { return nav; } };
        var localStorage = { setItem: function () {} };
        var window = { scrollTo: function () {} };
        var document = { querySelector: function () { return null; } };
        """ + code + """
        var fail = function (m) { console.error(m); process.exit(1); };
        wikiOpen('l1');
        if (S.view !== 'wiki' || hash !== '#wiki/l1') fail('open: ' + S.view + ' ' + hash);
        go('chat');
        if (hash !== '') fail('the article address stayed after leaving the Wiki: ' + hash);
        wikiOpen('l1'); go('home');
        if (hash !== '#home') fail('Songs after the Wiki: ' + hash);
        hash = '#wiki/l3'; S = {view: 'home'}; W.id = 'l3'; nav = {view: 'review', dir: '/songs/x'};
        start();
        if (reviewed || S.view !== 'wiki' || W.id !== 'l3' || hash !== '#wiki/l3') fail('shared link: ' + [reviewed, S.view, W.id, hash]);
        W.id = 'l1'; hash = '#wiki/l2'; renders = 0;
        wikiFromHash(); fromHash();
        if (W.id !== 'l2' || renders !== 1) fail('Back drew ' + renders + ' times');
        // QA 1.0.3: a tab has its own address, so a reload stays on it (in the DAW-first mode no address meant the DAW view)
        go('prefs');
        if (hash !== '#prefs') fail('Preferences left the address at ' + JSON.stringify(hash));
        go('store');
        if (hash !== '#store') fail('Store: ' + hash);
        hash = '#teach'; S.view = 'home'; fromHash();
        if (S.view !== 'teach' || hash !== '#teach') fail('a link to a tab lost its address: ' + [S.view, hash]);
        go('chat');                 // without HypnoDAW the address with no tab is the workspace, and Songs has its own
        if (hash !== '') fail('the workspace keeps no address: ' + hash);
        go('listening');
        if (hash !== '#listening') fail('Listening: ' + hash);
        go('home');
        if (hash !== '#home') fail('Songs without HypnoDAW needs its address: ' + hash);
        DAW_MODE = true; go('chat');
        if (hash !== '#chat') fail('the Assistant in the DAW-first mode needs its address: ' + hash);
        go('prefs'); go('home');
        if (hash !== '#home') fail('Home in the DAW-first mode needs its address: ' + hash);
        """
        r = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
