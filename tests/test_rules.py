import io
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from collections import Counter
from unittest.mock import patch

from front_matter import editor_input
from gamebook.compiler import compile_book
from gamebook.player import play
from generation import run
from test_generation import ScriptedAuthor

ROOT = Path(__file__).resolve().parents[1]
MANUSCRIPT = """## S01_start
The keeper shuts the gate.

**THE TOLL KEEPER - SKILL 8 / ENDURANCE 9**

Fight unless you have the token. You may escape after two completed rounds.

- If you have the token, show it. -> S01_bank
- If you escape, swim. -> S01_bank
- If you win, take the key. -> S01_key

## S01_key
Record the key. A second keeper bars the road.

**THE SECOND KEEPER - SKILL 7 / ENDURANCE 6**

- If you win, continue. -> S01_bank

## S01_bank
The crossing is behind you.
**The End**"""


class RulesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "adventures/river"
        self.folder.mkdir(parents=True)
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        for name in ("rules.md", "example_brief.md"):
            shutil.copy(ROOT / name, self.root)
        self.rules = (self.root / "rules.md").read_bytes().decode()
        self.author = ScriptedAuthor()
        self.author.script[2] = MANUSCRIPT

    def generate(self):
        run(self.root, "river", "S01", "fake", self.author)

    def test_zero_target_and_shared_context_without_extra_calls(self):
        (self.folder / "combat.json").write_text('{"target_fights":0}')
        self.generate()
        for i in (0,1,2):
            self.assertIn("<reader_rules>\n" + self.rules, self.author.calls[i][0])
            self.assertIn("Aim for 0 distinct", self.author.instructions[i])
        for i in (3,4):
            self.assertNotIn("<reader_rules>", self.author.calls[i][0])
            self.assertIn("never assume", self.author.instructions[i])
        book,_ = compile_book(self.folder)
        self.assertEqual(json.loads(editor_input(self.folder,book,None))["reader_rules"], self.rules)
        self.generate()
        self.assertEqual(len(self.author.calls),5)
        self.assertEqual((self.folder / "scenes/S01.md").read_text(),MANUSCRIPT)

    def test_legacy_copy_alone_does_not_enable_and_default_is_six(self):
        from gamebook.rulebook import target_fights
        shutil.copy(self.root / "rules.md",self.folder)
        self.generate()
        self.assertTrue(all("<reader_rules>" not in prompt for prompt,_ in self.author.calls))
        (self.folder / "combat.json").write_text("{}")
        self.assertEqual(target_fights(self.folder),6)

    def test_paper_encounter_player_and_numbered_pdf(self):
        try:
            import pymupdf as pdf
        except ImportError:
            self.skipTest("PDF dependency not installed")
        from gamebook.front_pages import compose
        from gamebook.print_pdf import export_pdf
        (self.folder / "combat.json").write_text("{}")
        self.generate()
        book, findings = compile_book(self.folder)
        self.assertFalse(findings)
        out = []
        commands = iter(["3","1","q"])
        play(book,self.folder,ask=lambda _:next(commands),show=out.append)
        for label in ("SKILL 8 / ENDURANCE 9","SKILL 7 / ENDURANCE 6","3. If you win, take the key.",
                      "2. If you escape, swim.","1. If you have the token","1. If you win, continue."):
            self.assertIn(label,"\n".join(out))
        base = self.folder / "front_matter"
        base.mkdir()
        plan = dict(title="Crossings",hook="You stand before the keeper.",cover_prompt="Water",sheet_prompt="Reeds",
                    image=dict(model="mock",size="1024x1536",quality="medium"),
                    styles=dict(cover="front_cover",sheet="front_sheet"),
                    areas=[dict(name="Equipment",weight=2,entries=["Letter"]),dict(name="Keywords",weight=1,entries=[])])
        (base/"plan.json").write_text(json.dumps(plan))
        (base/"how_to_play.md").write_text("Read the rules, prepare your sheet and begin.")
        with patch("socket.socket.connect",side_effect=AssertionError):
            front=compose(self.root,self.folder)
            path,starts=export_pdf(book,self.folder,47,front=front)
        with pdf.open(path) as doc:
            self.assertEqual([l["page"]+1 for l in doc[1].get_links()],
                             [starts["@rules"],starts["@sheet"],starts[book.start]])
            pages=doc.pages(starts["@rules"]-1,starts[book.start]-1)
            flags=pdf.TEXTFLAGS_TEXT & ~pdf.TEXT_PRESERVE_LIGATURES
            texts=[pg.get_text(clip=pdf.Rect(0,58,432,586),flags=flags) for pg in pages]
            # Tables may extract column-first; every reader-facing word must survive exactly once.
            words=lambda s: Counter(re.findall(r"\w+",s))
            self.assertEqual(words(" ".join(texts)),words(self.rules))
            self.assertTrue(any(all(t in " ".join(text.split()) for t in ("Normal","Desperate","Subtract 2","Your attack"))
                                for text in texts))
            for pid,p in book.passages.items():
                pg=doc[starts[pid]-1]
                for c,l in zip(p.choices,pg.get_links(),strict=True):
                    self.assertEqual(l["page"]+1,starts[c.target])
                    self.assertIn(c.label," ".join(pg.get_text().split()))
            self.assertIn("THE TOLL KEEPER",doc[starts[book.start]-1].get_text())

