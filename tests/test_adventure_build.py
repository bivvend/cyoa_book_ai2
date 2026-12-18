"""Fresh builds using the author boundary, not precompiled state fixtures."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from ai import Reply
from gamebook.compiler import compile_book
from gamebook.definition import validate
from gamebook.opening import Opening
from gamebook.paper import Paper
from gamebook.session import GameSession, UnavailableChoice
from generation import run
from replay_build import OPENING, ROOT, Replay


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "adventures" / "Fresh"
        self.folder.mkdir(parents=True)
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        self.path = self.folder / "state.json"

    def build(self, empty=False):
        brief = self.folder / "brief.md"
        if empty:
            brief.write_text("A solitary walk. No scores, gear, money or notes.")
        else:
            shutil.copy(ROOT / "adventures/Chimewake/brief.md", brief)
        author = Replay(empty=empty)
        with redirect_stdout(io.StringIO()):
            run(self.root, "Fresh", "all", "test", author)
            self.assertEqual(len(author.calls), 7 if empty else 8)
            run(self.root, "Fresh", "all", "test", author)
            self.assertEqual(len(author.calls), 7 if empty else 8)
        self.book, findings = compile_book(self.folder)
        self.assertFalse(findings)
        return GameSession(self.book, self.folder)

    def test_statless_empty_build(self):
        session = self.build(empty=True)
        self.assertEqual(session.view()["character"], dict(stats={}, equipment=[], notes=[], items=[], actions=[], equipped={}))
        self.assertTrue(session.view()["ended"])
        self.assertEqual(len(list(Paper(self.book, self.folder).setup())), 1)

    def test_roll_purchase_revisit_decline_and_save(self):
        with patch("gamebook.opening.random.randint", side_effect=[3, 2]) as dice:
            game = self.build()
            initial = game.view()
            self.assertEqual(initial, game.view())
            self.assertEqual(initial["character"]["stats"], {"Resonance": {"current": 5, "initial": 5}})
            bought = game.choose("S01_start:1")
            self.assertEqual(bought["character"]["equipment"],
                             ["Waxed cord", "Glass striker", "Sun chips: 4", "Tide beads: 3"])
            self.assertEqual(bought["character"]["notes"], [])
            self.assertEqual(bought["choices"][0]["id"], "S01_loft:1")
            game.write_save()
            restored = GameSession(self.book, self.folder)
            self.assertTrue(restored.load())
            self.assertEqual(restored.view()["character"], bought["character"])
            self.assertEqual(dice.call_count, 1)
            for _ in range(2):
                note = game.choose("S01_loft:2")["character"]["notes"]
                self.assertEqual(note, ["The bell calls the rain by its childhood name."])
                game.choose("S01_rim:1")
            game.choose("S01_loft:3")
            with self.assertRaises(UnavailableChoice):
                game.choose("S01_start:1")
            game.restart()
            declined = game.choose("S01_start:2")
            self.assertEqual(declined["character"]["equipment"], initial["character"]["equipment"])
            self.assertEqual(declined["character"]["stats"]["Resonance"]["current"], 4)
            with self.assertRaises(UnavailableChoice):
                game.choose("S01_loft:1")
            self.assertNotIn("Waxed cord", game.choose("S01_loft:4")["character"]["equipment"])

    def test_explicit_pdf_ignores_save_and_keeps_links(self):
        import pymupdf
        from gamebook.print_pdf import export_pdf
        game = self.build()
        game.choose("S01_start:1")
        game.write_save()
        with patch("gamebook.opening.random.randint", side_effect=AssertionError):
            path, starts = export_pdf(self.book, self.folder, 47, pdf_state="explicit")
            plain, _ = export_pdf(self.book, self.folder, 47)
        self.assertNotEqual(plain, path)
        with pymupdf.open(path) as doc:
            def text(pid):
                return " ".join(doc[starts[pid]-1].get_text().split())
            setup = text("@sheet")
            for line in ("roll 1d6+2 once", "Sun chips: 6", "Tide beads: 3", "Waxed cord"):
                self.assertIn(line, setup)
            self.assertNotIn("striker", setup)
            buy, decline = text("S01_start").split("Walk past")
            self.assertIn("Deduct 2 from Sun chips", buy)
            self.assertIn("Seal 1 is blank", buy)
            self.assertNotIn("Deduct", decline)
            self.assertIn("Only if you have Glass striker", text("S01_loft"))
            self.assertIn("Note: The bell calls", text("S01_rim"))
            for pid, passage in self.book.passages.items():
                self.assertNotIn("S01_", text(pid))
                self.assertEqual([l["page"] + 1 for l in doc[starts[pid]-1].get_links()],
                                 [starts[c.target] for c in passage.choices])

    def test_reject_invalid_generation_keep_previous_definition(self):
        self.build()
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            Opening.model_validate(dict(OPENING, equipment=OPENING["equipment"] * 2))
        scene = self.folder / "scenes/S01.md"
        scene.write_text(scene.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        changed = compile_book(self.folder)[0]
        with self.assertRaisesRegex(ValueError, "stale"):
            GameSession(changed, self.folder)
        for effect, error in [({"flags": {"cord": True}}, "duplicate starting grant"),
                              ({"add": {"chips": 6}}, "conflicting opening quantity"),
                              ({"flags": {"unresolved": True}}, "unresolved reference")]:
            author = Replay()
            with patch.object(author, "generate", return_value=Reply(json.dumps({"entries": {"S01_start": effect}}))), \
                    self.assertRaisesRegex(ValueError, "S01_start.*" + error):
                run(self.root, "Fresh", "all", "test", author)
            self.assertEqual(self.path.read_bytes(), before)

    def test_private_facts_visits_alternatives_limits_and_costs(self):
        self.build()
        spec = json.loads(self.path.read_bytes())
        spec["start"]["flags"]["private_event"] = False
        spec["entries"]["S01_rim"]["flags"]["private_event"] = True
        spec["entries"]["S01_rim"]["add"] = {"resonance": 100, "chips": 1}
        rule = spec["choices"][1]
        rule.pop("flags")
        rule["any_of"] = [{"flags": {"striker": True}}, {"visited": {"S01_rim": True},
                           "flags": {"private_event": True}, "quantities": {"chips": {"min": 7, "max": 7}}}]
        del spec["choices"][0]["quantities"]
        self.assertEqual(validate(self.book, spec)["choices"][0]["quantities"], {"chips": {"min": 2}})
        with patch("gamebook.paper.load_definition", return_value=spec):
            paper = Paper(self.book, self.folder)
            instructions = paper.choice("S01_loft", self.book.passages["S01_loft"].choices[0])
            self.assertIn(" or ", instructions)
            self.assertIn("Seal", instructions)
            self.assertNotIn("private_event", instructions)
            self.assertNotIn("S01_", instructions)
        with patch("gamebook.state.load_definition", return_value=spec):
            game = GameSession(self.book, self.folder)
        initial = game.view()["character"]["stats"]
        game.choose("S01_start:2")
        for _ in range(2):
            game.choose("S01_loft:2")
            view = game.choose("S01_rim:1")
            self.assertEqual(view["choices"][0]["id"], "S01_loft:1")
            self.assertEqual(view["character"]["stats"], initial)
            self.assertIn("Sun chips: 7", view["character"]["equipment"])
            self.assertNotIn("private_event", json.dumps(view))
