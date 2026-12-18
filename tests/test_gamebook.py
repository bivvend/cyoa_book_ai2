import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from gamebook.compiler import compile_book, export
from gamebook.player import play
from replay_build import EMPTY
from state_plan import plan_state
from test_generation import ScriptedAuthor


ROOT = Path(__file__).resolve().parents[1]
BODY = ("\r\n“Snow,” she says. Keep **six coins**.\r\n\r\n- bread\r\n- salt\r\n"
        "A -> B is ordinary prose.\n~~~md\n## S01_fake\n- Example -> S01_fake\n~~~\n\n")
OPENING = ("\ufeff# Winter\r\nBefore the fire.\r\n## S01_start\r\n" + BODY +
           "- If you paid -> in full, enter. -> S01_fire\r\n"
           "- Otherwise, enter quietly. -> S01_fire\r\n\r\n"
           "## S01_fire\nFlames lean sideways.\n- Revisit the snow. -> S01_start\n"
           "- Leave for home. -> S01_end\n- Follow the road. -> S02_start\n\n"
           "## S01_end\nHome at last.\n\n**The End**")


class GamebookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "adventures" / "winter"
        self.scenes = self.folder / "scenes"
        self.scenes.mkdir(parents=True)
        self.scene("S01", OPENING)
        (self.folder / "brief.md").write_text("A winter journey.")
        shutil.copytree(ROOT / "prompts", self.root / "prompts")

    def scene(self, sid, value):
        (self.scenes / (sid + ".md")).write_bytes(value.encode())

    def prepare(self):
        (self.folder / "outline.json").write_text(json.dumps(dict(opening=EMPTY, scenes=[{"id": "S01"}, {"id": "S02"}])))
        book, _ = compile_book(self.folder)
        plan_state(self.root, self.folder, book, model="test", author=ScriptedAuthor())

    def play(self, commands, debug=False):
        self.prepare()
        book, findings = compile_book(self.folder)
        self.assertFalse([f for f in findings if f.severity == "error"])
        out = []
        inputs = iter(commands)
        play(book, self.folder, debug, lambda _: next(inputs), out.append)
        return "\n".join(out)

    def test_export_fragments_and_graph(self):
        book, findings = compile_book(self.folder)
        self.assertEqual([f.severity for f in findings], ["info"])
        path = export(book, self.folder)
        raw = path.read_bytes()
        scene = json.loads(raw)["scenes"][0]
        self.assertGreater(len(scene["fragments"]), 1)
        self.assertEqual("".join(f["raw"] for f in scene["fragments"]).encode(), OPENING.encode())
        self.assertEqual(book.passages["S01_start"].body, BODY)
        c = book.passages["S01_start"].choices[0]
        self.assertEqual(next(f["raw"] for f in scene["fragments"] if f["line"] == c.line), c.raw)
        self.assertFalse(any(f["kind"] in ("blank", "separator") for f in scene["fragments"]))
        self.assertTrue(any("- bread\r\n- salt" in f["raw"] for f in scene["fragments"]))
        self.assertEqual(export(compile_book(self.folder)[0], self.folder).read_bytes(), raw)
        dot = export(book, self.folder, True).read_text()
        self.assertEqual(dot.count('"S01_start" -> "S01_fire"'), 2)
        self.assertIn("doublecircle", dot)
        self.assertIn("style=dashed", dot)

    def test_reader_prose_options_end_and_revisits(self):
        # Confirm the literal fenced example is visible, but is not a choice.
        out = self.play(["99", "1", "1", "2", "b", "b", "2", "q"])
        pos = 0
        for token in ["Before the fire.", BODY, "1. If you paid -> in full, enter.",
                      "2. Otherwise, enter quietly.", "displayed options", "Flames lean sideways.",
                      BODY, "Flames lean sideways.", BODY, "Flames lean sideways.",
                      "Home at last.\n\n**The End**"]:
            pos = out.index(token, pos) + len(token)
        self.assertNotIn("S01_fire", out)
        self.assertNotIn("S02_start", out)
        self.assertIn("[S01_start scenes/S01.md:3]", self.play(["q"], True))

    def test_broken_and_ambiguous_locations(self):
        self.scene("S01", "## S01_start\n- Go -> S02_strat\n- Go far -> S99_start\n"
                   "## S01_start\n- Typo -> ?\n")
        self.scene("S02", "## S02_other\n- Missing -> S02_start")
        _, findings = compile_book(self.folder)
        text = "\n".join(map(str, findings))
        for token in ["scenes/S01.md:4 S01_start Duplicate ID; first defined at scenes/S01.md:1",
                      "scenes/S01.md:2 S01_start Broken target: S02_strat",
                      "scenes/S02.md:2 S02_other Broken target: S02_start",
                      "Broken target: S99_start", "scenes/S01.md:5 S01_start Suspicious"]:
            self.assertIn(token, text)
        (self.scenes / "S01.md").write_bytes(b"hi\r\n\xff")
        _, findings = compile_book(self.folder)
        self.assertIn("error: scenes/S01.md:2  Invalid UTF-8", list(map(str, findings)))
        self.assertTrue(any("Missing start" in f.message for f in findings))

    def test_reachability_and_unfamiliar_material(self):
        self.scene("S01", "## S01_start\n- Earlier -> S01_start\nNot a navigation group.\n"
                   "- Round -> S01_start\n- Leave -> S02_start\n- Trap -> S01_trap\n- Trap -> S01_trap\n"
                   "## S01_trap\n- Stay -> S01_trap\n## S01_lost\nA final sentence.")
        book, findings = compile_book(self.folder)
        self.assertIn("- Earlier -> S01_start\nNot a navigation group.", book.passages["S01_start"].body)
        trapped = [f for f in findings if "No path" in f.message]
        self.assertEqual([f.passage for f in trapped], ["S01_trap"])
        text = "\n".join(map(str, findings))
        for msg in ["Non-trailing choice", "Duplicate choice", "No choices or ending marker", "Unreachable"]:
            self.assertIn(msg, text)

    def test_save_notes_resume_new_scene_and_back(self):
        self.play(["2", "n", "a", "# Notes", "six coins", ".", "s", "q"])
        out = self.play(["y", "n", "r", "five coins", ".", "b", "1", "3", "q"])
        self.assertIn("# Notes\nsix coins", out)
        self.assertIn("current manuscript ends here", out)
        save = self.folder / "saves/progress.json"
        before = save.read_bytes()
        self.assertEqual(json.loads(before)["pending"], "S02_start")
        self.scene("S02", "## S02_start\nNewly written.\n**The End**")
        export(compile_book(self.folder)[0], self.folder)
        self.assertEqual(save.read_bytes(), before)
        self.assertEqual((self.scenes / "S01.md").read_bytes(), OPENING.encode())
        out = self.play(["y", "2", "3", "b", "n", "", "r", "y", "q"])
        for token in ["incompatible", "Newly written.", "Flames lean sideways.", "five coins", "Before the fire."]:
            self.assertIn(token, out)
        self.assertEqual(save.read_bytes(), before)
        for malformed in [b"bad json", b'{"current":[]}', b'{"current":"S99_old","history":[],"pending":null}']:
            save.write_bytes(malformed)
            self.assertIn("position unchanged", self.play(["y", "q"]))

    def test_offline_cli_without_generation_modules_or_network(self):
        # Independent CLI processes, no authoring modules or network.
        self.prepare()
        shutil.copy(ROOT / "main.py", self.root)
        shutil.copytree(ROOT / "gamebook", self.root / "gamebook")
        guard = ("import sys,runpy\n"
                 "def guard(event,args):\n"
                 " if event.startswith('socket.') or (event=='import' and args[0] in "
                 "('config','ai','openai','generation')): raise AssertionError(event)\n"
                 "sys.addaudithook(guard)\nrunpy.run_path('main.py',run_name='__main__')")
        env = {k:v for k,v in os.environ.items() if k not in ("OPENAI_API_KEY", "OPENAI_MODEL")}
        env["PYTHONIOENCODING"] = "utf-8"

        def cli(*args):
            return subprocess.run([sys.executable, "-B", "-c", guard, "--adventure", "winter", *args],
                                  cwd=self.root, input="q\n", encoding="utf-8", env=env, capture_output=True)

        mechanics = self.folder / "build/mechanics.json"
        original = mechanics.read_bytes()
        for action in ("--check", "--play", "--compile", "--graph"):
            result = cli(action)
            self.assertEqual(result.returncode, 0, result.stderr)
            if action in ("--check", "--play"):
                self.assertEqual(list(mechanics.parent.iterdir()), [mechanics])
                self.assertEqual(mechanics.read_bytes(), original)
        path = self.folder / "build/gamebook.json"
        old = path.read_bytes()
        self.scene("S01", "## S01_start\n- Broken -> S01_typo")
        self.assertNotEqual(cli("--compile").returncode, 0)
        self.assertEqual(path.read_bytes(), old)
        self.assertNotEqual(cli("--play", "--until", "S03").returncode, 0)

    def test_original_opening_two_routes_if_available(self):
        original = ROOT / "adventures/tooth/scenes/S01.md"
        if not original.exists():
            self.skipTest("Original manuscript absent; fixture playthroughs still run")
        shutil.copyfile(original, self.scenes / "S01.md")
        book, _ = compile_book(self.folder)
        routes = [
            "start shop medicine square inn_door",
            "start shrine carving shop price square mine_yard mine_work inn_door",
        ]
        for i, route in enumerate(routes):
            ids = ["S01_" + part for part in route.split()]
            commands = []
            for src, dest in zip(ids, ids[1:] + ["S02_start"]):
                if src not in book.passages or not any(c.target == dest for c in book.passages[src].choices):
                    self.skipTest("Original demonstration route no longer matches edited manuscript")
                commands.append(next(str(n) for n,c in enumerate(book.passages[src].choices,1) if c.target == dest))
            out = self.play((["n"] if i else []) + commands + ["q"])
            self.assertIn("current manuscript ends here", out)
            self.assertEqual("Never carry a red light out of the mountain." in out, bool(i))

    def test_multi_digit_choice_and_manuscript_edit_on_relaunch(self):
        options = "".join(f"- Door {n} -> S01_home\n" for n in range(1, 11))
        self.scene("S01", "## S01_start\nPick a door.\n" + options + "## S01_home\nTea.\n**The End**")
        out = self.play(["10", "q"])
        self.assertIn("9. Door 9\n10. Door 10", out)
        self.assertIn("Tea.", out)
        self.scene("S01", "## S01_start\nEdited sentence.\n**The End**")
        self.assertIn("Edited sentence.", self.play(["q"]))

    def test_outline_order_extras_and_gap(self):
        for sid in ("S10", "S03", "S02"):
            self.scene(sid, f"## {sid}_start\n**The End**")
        book, findings = compile_book(self.folder)
        self.assertEqual([s.id for s in book.scenes], ["S01", "S02", "S03", "S10"])
        self.assertTrue(any("Gap" in f.message for f in findings))
        (self.folder / "outline.json").write_text(json.dumps(
            {"scenes": [{"id": s} for s in ["S01", "S03", "S02"]]}))
        book, findings = compile_book(self.folder)
        self.assertEqual([s.id for s in book.scenes], ["S01", "S03", "S02", "S10"])
        self.assertTrue(any("absent from outline" in f.message for f in findings))
