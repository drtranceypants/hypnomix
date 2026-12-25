"""The documents of the Workshop tools: what they say must still be what the tools do.

Every check here reads a document and compares it with the code or with a run of the tool on the foundation's fixture song: the
questions the walk-through pastes, the --answer lines the overviews show, the counts written by hand, the roadmap's Next list, the
way the Assistant's module is named. Nothing here judges how anything sounds.
"""
import io
import json
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.app import teacher as T                          # noqa: E402
from hypnomix.create import CreateError, granulate, leadsheet as L   # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ARTICLES = ROOT / "hypnomix" / "app" / "wiki" / "articles"
GUIDE = ROOT / "docs" / "guides" / "10-making-new-parts.md"
OVERVIEWS = [ROOT / "README.md", ROOT / "GUIDE.md", GUIDE]
_TMP = []
_CACHE = {}


def read(p):
    return Path(p).read_text(encoding="utf-8")


def tmp_dir():
    d = Path(tempfile.mkdtemp(prefix="hypnomix-create-docs-test-"))
    _TMP.append(d)
    return d


def tearDownModule():
    for d in _TMP:
        shutil.rmtree(d, ignore_errors=True)


def run(mod, argv):
    buf = io.StringIO()
    err = None
    with redirect_stdout(buf):
        try:
            mod.main([str(a) for a in argv])
        except CreateError as e:
            err = str(e)
    return buf.getvalue(), err


def song():
    """The walk-through's test song (16 bars, 100 BPM, A minor, Am F C G) and its lead sheet as read from the recording."""
    if "song" not in _CACHE:
        s = F.song(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
        d = tmp_dir()
        s.write_wavs(d)
        text, err = run(L, [d / "mix.wav", "--drums", d / "drums.wav", "--vocal", d / "vocal.wav", "--name", "Song",
                            "--out", d / "lead"])
        assert err is None, err
        sheet = json.loads(read(d / "lead" / "leadsheet-1" / "sheet.json"))
        _CACHE["song"] = (s, d, text, sheet)
    return _CACHE["song"]


def leadsheet_lines(path):
    """Every `hypnomix leadsheet SHEET ... --approve` command line in a document, comment taken off, as an argument list."""
    out = []
    for line in read(path).splitlines():
        line = line.strip()
        if not line.startswith("hypnomix leadsheet") or "--approve" not in line:
            continue
        line = re.sub(r"\s+#.*$", "", line)
        args = shlex.split(line)[2:]
        out.append(args)
    return out


class WalkThroughTwo(unittest.TestCase):
    """The guide pasted a report and answered its questions. The reader changed under it once; this keeps them together."""

    def test_the_guide_pastes_the_questions_the_reader_asks_now(self):
        _, _, text, sheet = song()
        real = re.findall(r"^\s+(\d+)\. (.*)$", text.split("Song  -")[0], re.M)
        block = read(GUIDE).split("QUESTIONS (answer with --answer N=")[1].split("```")[0]
        pasted = re.findall(r"^\s+(\d+)\. (.*)$", block, re.M)
        self.assertEqual(len(pasted), len(real), "the guide pastes a different number of questions than the reader prints")
        self.assertEqual(len(real), len(sheet["questions"]))
        for (n1, t1), (n2, t2) in zip(pasted, real):
            self.assertEqual(n1, n2)
            self.assertEqual(t1.split(":")[0].split("?")[0], t2.split(":")[0].split("?")[0])

    def test_every_approve_line_in_the_overviews_answers_every_question_first(self):
        _, d, _, sheet = song()
        n_q = len(sheet["questions"])
        self.assertGreater(n_q, 0)
        seen = 0
        for doc in OVERVIEWS:
            for args in leadsheet_lines(doc):
                if "--answer" not in args:
                    continue
                seen += 1
                self.assertEqual(len([a for a in args if a == "--answer"]), n_q,
                                 f"{doc.name}: the line shows {args} but the test song has {n_q} questions")
                out = tmp_dir()
                argv = [d / "lead" / "leadsheet-1" / "sheet.json"] + list(args[1:])
                argv[argv.index("--out") + 1] = out        # the line writes into "lead"; the test into a fresh folder
                text, err = run(L, argv)
                self.assertIsNone(err, f"{doc.name}: {err}")
                new = json.loads(read(out / "leadsheet-1" / "sheet.json"))
                self.assertTrue(new.get("approved"), doc.name)
                self.assertEqual(new["questions"], [], f"{doc.name}: the sheet was approved with questions still open")
        self.assertGreaterEqual(seen, 3, "README, GUIDE.md and the guide should each show the line")

    def test_the_guide_does_not_name_a_question_that_does_not_exist(self):
        _, _, _, sheet = song()
        n_q = len(sheet["questions"])
        for args in leadsheet_lines(GUIDE):
            for a in args:
                m = re.match(r"^(\d+)=", a)
                if m:
                    self.assertLessEqual(int(m.group(1)), n_q, f"the guide answers question {m.group(1)}; the sheet has {n_q}")

    def test_the_granulate_length_is_written_as_the_tool_prints_it(self):
        _, d, _, sheet = song()
        ok = tmp_dir()
        out, err = run(L, [d / "lead" / "leadsheet-1" / "sheet.json", "--answer", "1=ok", "--answer", "2=F", "--answer", "3=C",
                           "--answer", "4=ok", "--approve", "--out", ok])
        self.assertIsNone(err, err)
        text, err = run(granulate, [d / "vocal.wav", "--sheet", ok / "leadsheet-1" / "sheet.json", "--bars", "9-12",
                                    "--preset", "bloom"])
        self.assertIsNone(err, err)
        m = re.search(r"bars 9-12 -> (\d+\.\d\d) s", text)
        self.assertIsNotNone(m, text[:300])
        guide = read(GUIDE)
        self.assertIn(f"Four takes of {m.group(1)} seconds", guide)
        self.assertNotIn("9.59 seconds", guide)


class CountsWrittenByHand(unittest.TestCase):
    def test_lesson_counts_match_the_complete_course(self):
        per = {daw: sum(len(c["steps"]) for c in T.steps(daw, "az")) for daw in T.DAWS}
        n_ch = len(T.CHAPTERS)
        lo, hi = min(per.values()), max(per.values())
        files = [ROOT / "README.md", ARTICLES / "25-chores.html", ARTICLES / "26-features.html"]
        found = 0
        for f in files:
            for m in re.finditer(r"(\d+) chapters, (\d+) to (\d+) lessons", read(f)):
                found += 1
                self.assertEqual((int(m.group(1)), int(m.group(2)), int(m.group(3))), (n_ch, lo, hi), f.name)
        self.assertGreaterEqual(found, 3)

    def test_create_command_counts_match_the_command_list(self):
        names = [n for title, cmds in cli.GROUPS if title.startswith("Workshop") for n, _, _ in cmds]
        n = len(names)
        self.assertIn(f"The {n} Workshop commands", read(ROOT / "README.md"))
        self.assertIn(f"There are {n} Workshop commands", read(ARTICLES / "30-create.html"))
        readme = read(ROOT / "README.md")
        for name in names:
            self.assertRegex(readme, r"\| `%s` \|" % re.escape(name), f"README's catalogue has no row for {name}")

    def test_the_number_of_skills_matches_the_folder(self):
        skills = [p for p in (ROOT / "skills").iterdir() if (p / "SKILL.md").is_file()]
        words = {6: "Six", 7: "Seven", 8: "Eight", 9: "Nine"}
        self.assertIn(f"{words[len(skills)]} skills ship in `skills/`", read(ROOT / "README.md"))
        self.assertTrue((ROOT / "skills" / "create-parts" / "SKILL.md").is_file())


class TheAssistantsModule(unittest.TestCase):
    def test_askpart_is_shown_as_a_module_never_as_a_command(self):
        # askpart is not in the command list; it runs as `python -m hypnomix.create.askpart`
        self.assertNotIn("askpart", cli.COMMANDS)
        for f in [GUIDE, ROOT / "docs" / "CREATE.md", ROOT / "skills" / "create-parts" / "SKILL.md", ROOT / "README.md",
                  ROOT / "GUIDE.md", ROOT / "AGENTS.md", ARTICLES / "30-create.html",
                  ROOT / "hypnomix" / "app" / "lessons" / "ch14_create.py",
                  ROOT / "hypnomix" / "app" / "lessons" / "ch14_create_steps.py",
                  ARTICLES / "30-askpart.html", ROOT / "hypnomix" / "create" / "askpart.py"]:
            self.assertNotRegex(read(f), r"hypnomix askpart", f.name)


class TheRoadmap(unittest.TestCase):
    NEXT = ["The Workshop tools, opened and heard", "A model that writes notes itself, as an option",
            "Real-time devices for Live", "More DAWs for"]

    def test_the_five_create_items_are_under_next_and_not_only_under_later(self):
        text = read(ROOT / "docs" / "ROADMAP.md")
        nxt = text.split("## (b) Next")[1].split("## (c) Later")[0]
        later = text.split("## (c) Later")[1]
        for item in self.NEXT:
            self.assertIn(item, nxt, item)
        self.assertNotIn("A model that writes notes itself", later)
        self.assertNotIn("Real-time devices for Live", later)

    def test_the_wiki_next_page_lists_them_in_its_numbered_list(self):
        html = read(ARTICLES / "27-next.html")
        ol = html.split("<ol>")[1].split("</ol>")[0]
        for item in self.NEXT:
            self.assertIn(item, ol, item)
        later = html.split("<b>Later.</b>")[1].split("</p>")[0]
        self.assertNotIn("proposes notes itself", later)
        self.assertNotIn("real-time devices", later)


class LessonsStaySayingWhatTheToolDoes(unittest.TestCase):
    def test_chord_reading_does_not_claim_to_remove_drums_and_vocal_from_a_mix(self):
        step = next(s for c in T.CHAPTERS for s in c["steps"] if s["id"] == "cr-chords")
        text = " ".join(step["say"])
        self.assertNotIn("with the drums and the vocal taken out", text)
        self.assertIn("drum hits", text)
        self.assertIn("stems", text)


class TheFaq(unittest.TestCase):
    def test_can_it_write_music_for_me_is_answered_honestly(self):
        html = read(ARTICLES / "28-faq.html")
        self.assertIn("Can it write music for me?", html)
        item = html.split("Can it write music for me?")[1].split("</details>")[0].lower()
        for phrase in ("by rule", "facts of", "several takes", "these tools do <b>not</b> generate audio with an ai model", "your music stays yours",
                       "that one does use a music model", "only when you ask"):
            self.assertIn(phrase, item)


if __name__ == "__main__":
    unittest.main()
