from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from ai import Reply
from replay_build import EMPTY as OPENING
from generation import run, writer_input
from usage import estimate


ROOT = Path(__file__).resolve().parents[1]
OUTLINE = json.dumps({"opening": OPENING, "scenes": [
    {"id": f"S{i:02d}", "title": f"Place {i}", "description": f"Opportunity {i}"}
    for i in range(1, 6)
]})
PLOT = "Opening intention\n" * 150 + "Last secret: the tooth is porcelain.\r\n"
MEMORY = json.dumps({"entries": [
    dict(name="Sketch", category="knowledge", description="Only if told: three slow taps.",
         source_passage="S01_talk"),
    dict(name="Sketch", category="object", description="Bought, not heard.", source_passage="S01_shop")
]})
EMPTY = '{"entries":[]}'
SCRIPT = [PLOT, OUTLINE, "## S01_start\n- Talk. -> S01_talk\n## S01_talk\r\nFirst manuscript\n## S01_shop", "First note", MEMORY,
          "Second manuscript\r\nLast line.", "Second note", EMPTY, "Third manuscript", "Third note", EMPTY]


class ScriptedAuthor:
    def __init__(self):
        self.script = list(SCRIPT)
        self.calls = []
        self.instructions = []
        self.mechanics = []

    def generate(self, model, instructions, prompt, *, structured, on_poll=None):
        if instructions.startswith(("Compile the actual", "Review the compiled")):
            self.mechanics.append(json.loads(prompt))
            return Reply('{"changes":[],"ambiguous":[]}' if "proposed_state" in self.mechanics[-1] else '{}')
        self.instructions.append(instructions)
        self.calls.append((prompt, structured))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, Reply) else Reply(item, tokens=37)


class GenerationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        shutil.copy(ROOT / "example_brief.md", self.root)
        self.folder = self.root / "adventures" / "harbour"
        self.author = ScriptedAuthor()

    def generate(self, until="S03", **options):
        with redirect_stdout(io.StringIO()):
            run(self.root, "harbour", until, "fake-model", self.author, **options)

    def test_outline_separates_cover_from_mechanics_and_build_generates_once(self):
        from unittest.mock import Mock
        from test_illustrations import png
        cover = {"title": "The Harbour", "motif": "a ship's wheel"}
        self.author.script[1] = json.dumps(dict(json.loads(OUTLINE), cover=cover))
        self.author.image = Mock(return_value=png(64, 64))
        self.generate("outline")
        self.author.image.assert_not_called()
        self.assertEqual(json.loads((self.folder / "illustrations/cover.json").read_text()), cover)
        self.assertEqual(json.loads((self.folder / "outline.json").read_text()), json.loads(OUTLINE))
        self.generate("S01")
        self.generate("S02")
        self.author.image.assert_called_once()

    def test_full_run_and_context(self):
        self.generate()
        ids = ["S01", "S02", "S03"]
        expected = {"brief.md", "plot.md", "outline.json", "usage.jsonl", "state.json", "build/mechanics.json"} | {
            f"{folder}/{sid}.md" for sid in ids for folder in ["scenes", "scene_notes"]} | {f"memory/{sid}.json" for sid in ids}
        self.assertEqual(expected, {p.relative_to(self.folder).as_posix()
                                    for p in self.folder.rglob("*") if p.is_file()})
        self.assertEqual(len(self.author.mechanics), 2)
        self.assertEqual([flag for _, flag in self.author.calls], [False, "outline"] + [False, False, "memory"] * 3)
        prompts = [prompt for prompt, _ in self.author.calls]
        for content in [PLOT, OUTLINE, SCRIPT[3], SCRIPT[5],
                        (self.root / "example_brief.md").read_bytes().decode()]:
            self.assertIn(content, prompts[8])
        for i in (2, 5, 8):
            self.assertEqual(prompts[i+1], prompts[i+2])
            self.assertIn(SCRIPT[i], prompts[i+1])
        self.assertNotIn("memory_S01", prompts[2])

    def test_stop_resume_and_custom_brief(self):
        self.folder.mkdir(parents=True)
        (self.folder / "brief.md").write_text("My custom brief", encoding="utf-8")
        for stage, count in [("outline", 2), ("S01", 5), ("S03", 11), ("S03", 11)]:
            self.generate(stage)
            self.assertEqual(count, len(self.author.calls))
        self.assertIn("My custom brief", self.author.calls[8][0])

    def test_resume_after_note_failure(self):
        self.author.script.insert(6, RuntimeError("offline"))
        with self.assertRaisesRegex(RuntimeError, "offline"):
            self.generate()
        scene = self.folder / "scenes" / "S02.md"
        self.assertEqual(scene.read_bytes().decode(), SCRIPT[5])
        self.assertFalse((self.folder / "scene_notes" / "S02.md").exists())
        edit = "Edited\r\nmanuscript — intact."
        scene.write_bytes(edit.encode())
        self.generate()
        self.assertEqual(len(self.author.calls), 12)
        for prompt, _ in self.author.calls[7:10]:
            self.assertIn(edit, prompt)
        self.assertEqual(scene.read_bytes().decode(), edit)

    def test_unfinished_scene_is_not_saved(self):
        self.generate("outline")
        for response in [Reply("   "), Reply("partial prose", "incomplete", "max_output_tokens")]:
            self.author.script.insert(0, response)
            with self.assertRaisesRegex(ValueError, "not saved"):
                self.generate("S01")
            self.assertFalse((self.folder / "scenes" / "S01.md").exists())
        self.generate("S01")

    def test_invalid_outline_not_cached(self):
        self.author.script[1] = json.dumps({"opening": OPENING, "scenes": []})
        with self.assertRaisesRegex(ValueError, "at least one scene"):
            self.generate()
        self.assertTrue((self.folder / "plot.md").exists())
        self.assertFalse((self.folder / "outline.json").exists())


    def test_comparison_is_bounded_and_preserves_independent_sources(self):
        self.generate()
        for sid in ("S03", "S04"):
            (self.folder / "scenes" / f"{sid}.md").write_text("Future prose", encoding="utf-8")
            (self.folder / "memory" / f"{sid}.json").write_text("Invalid future memory", encoding="utf-8")
        compact, full = [writer_input(self.folder, "S03", mode) for mode in ("compact", "full")]
        self.assertEqual(writer_input(self.folder, "S02", "compact"), writer_input(self.folder, "S02", "full"))
        for prompt in [compact, full]:
            self.assertEqual(prompt.count(SCRIPT[5]), 1)
            self.assertNotIn("Future prose", prompt)
            self.assertNotIn("Second note", prompt)
            self.assertIn("[S01_talk] Sketch (knowledge) — Only if told: three slow taps.", prompt)
            self.assertIn("[S01_shop] Sketch (object) — Bought, not heard.", prompt)
        self.assertEqual(full.count(SCRIPT[2]), 1)
        self.assertNotIn(SCRIPT[3], full)
        self.assertNotIn(SCRIPT[2], compact)
        self.assertEqual(compact.count(SCRIPT[3]), 1)

    def test_legacy_backfill_without_changing_originals(self):
        originals = {"brief.md": "Original brief", "plot.md": PLOT, "outline.json": OUTLINE,
                     "scenes/S01.md": SCRIPT[2], "summaries/S01.md": "Spurious universal fact"}
        for name, value in originals.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value.encode())
        self.author.script = SCRIPT[3:]
        self.generate(memory_only=True)
        self.generate(memory_only=True)
        self.assertEqual(len(self.author.calls), 2)
        for name, value in originals.items():
            self.assertEqual((self.folder / name).read_bytes(), value.encode())
        self.generate()
        for prompt, _ in self.author.calls:
            self.assertNotIn("Spurious universal fact", prompt)

    def test_memory_failure_and_explicit_refresh(self):
        self.author.script.insert(4, RuntimeError("interrupted"))
        with self.assertRaises(RuntimeError):
            self.generate()
        self.assertEqual((self.folder / "scene_notes/S01.md").read_bytes(), SCRIPT[3].encode())
        self.generate()
        self.assertEqual(len(self.author.calls), 12)
        paths = [self.folder / name for name in ["scene_notes/S01.md", "memory/S01.json"]]
        (self.folder / "scenes/S01.md").write_bytes(b"Edited scene")
        originals = [p.read_bytes() for p in paths]
        self.author.script = ["replacement", "not JSON"]
        with self.assertRaises(ValueError):
            self.generate(refresh_memory="S01")
        self.assertEqual([p.read_bytes() for p in paths], originals)
        self.author.script = ["replacement", EMPTY]
        self.generate(refresh_memory="S01")
        self.assertEqual([p.read_bytes() for p in paths], [b"replacement", EMPTY.encode()])
        self.assertEqual((self.folder / "scenes/S01.md").read_bytes(), b"Edited scene")
        for prompt, _ in self.author.calls[-4:]:
            self.assertIn("Edited scene", prompt)

    def test_usage_counts_cached_input_once_and_preserves_unknowns(self):
        self.author.script[0] = Reply(PLOT, input_tokens=100, cached_input_tokens=40, output_tokens=10)
        self.generate("outline", rates={"currency": "GBP", "input": 3, "cached_input": 1, "output": 5})
        rows = [json.loads(line) for line in (self.folder / "usage.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[0]["estimated_cost"], 270 / 1_000_000)
        self.assertEqual(rows[0]["currency"], "GBP")
        self.assertIsNone(estimate(rows[0], {"input": 3, "output": 5}))
        self.assertIsNone(rows[1]["cached_input_tokens"])
        self.assertIsNone(rows[1]["estimated_cost"])

    def test_named_adventure_stop_resume_and_finish(self):
        import main
        from unittest.mock import patch
        name = "Glass Harbour"
        folder = self.root / "adventures" / name
        self.author.script.extend(["Fourth", "Fourth note", EMPTY, "Final", "Final note", EMPTY])
        def invoke(*args):
            with patch.object(main, "__file__", str(self.root / "main.py")), patch("ai.Author", return_value=self.author), patch("sys.argv", ["main.py", "--adventure", name, *args]), redirect_stdout(io.StringIO()):
                main.main()

        invoke("--until", "S04")
        self.assertTrue((folder / "memory/S04.json").exists())
        self.assertFalse((folder / "scenes/S05.md").exists())
        self.assertIn("S05_start", self.author.calls[11][0])
        self.assertIn(name, self.author.calls[0][0])
        invoke()
        self.assertEqual(len(self.author.calls), 14)
        invoke("--complete")
        self.assertIn("Final scene:", self.author.calls[14][0])
        invoke("--until", "all")
        self.assertEqual(len(self.author.calls), 17)
        self.assertFalse(self.folder.exists())
        (folder / "memory/S05.json").unlink()
        self.author.script.extend([EMPTY, "Updated note", EMPTY])
        invoke("--memory-only")
        invoke("--refresh-memory", "S04")
        self.assertEqual(len(self.author.calls), 20)
        with self.assertRaisesRegex(ValueError, "last scene: S05"):
            run(self.root, name, "S06", "fake-model", self.author)

    def test_staged_jeopardy_and_ordered_completion(self):
        from gamebook.compiler import compile_book, ending_report
        from gamebook.player import play

        ids = ["S01", "S02", "S03", "S04", "S17"]
        self.author.script[1] = json.dumps({"opening": OPENING, "scenes": [
            {"id": sid, "title": sid, "description": "A situation"} for sid in ids]})
        for i in range(3):
            self.author.script[2 + 3*i] = f"## {ids[i]}_start\n- Continue. -> {ids[i+1]}_start"
        self.generate()
        book, findings = compile_book(self.folder)
        self.assertIn("none yet", " ".join(ending_report(book)))
        self.assertEqual(book.continuations, ["S04_start"])
        originals = {p: p.read_bytes() for p in self.folder.rglob("*")
                     if p.is_file() and p.name not in ("usage.jsonl", "state.json", "mechanics.json")}

        fourth = ("## S04_start\nThe cracked support shifts.\n- Reach under it. -> S04_fall\n"
                  "- Step back. -> S04_safe\n## S04_fall\nYou pocket the silver buckle. The roof falls.\n"
                  "**The End**\n## S04_safe\nClear air.\n- Walk out. -> S17_start")
        note = "Everyone saw the cracked support; the silver buckle belongs only to the terminal branch."
        memory = json.dumps({"entries": [
            dict(name="Support", category="knowledge", description="Shared warning: cracked support.",
                 source_passage="S04_start"),
            dict(name="Buckle", category="object", description="Terminal only; unavailable later.",
                 source_passage="S04_fall")]})
        self.author.script = [fourth, note, memory]
        self.generate("S04")
        self.assertEqual(len(self.author.calls), 14)
        self.assertFalse((self.folder / "scenes/S17.md").exists())
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})
        self.assertIn("S17_start", self.author.calls[11][0])
        self.assertIn("fatal and unsuccessful branches", self.author.instructions[11])
        for i in (12, 13):
            self.assertIn("terminal branch", self.author.instructions[i])
            self.assertIn(fourth, self.author.calls[i][0])
        self.assertIn("terminal-only", self.author.instructions[11])
        book, findings = compile_book(self.folder)
        self.assertFalse([f for f in findings if f.severity == "error"])
        self.assertEqual(book.continuations, ["S17_start"])
        for options, terminal in [("1111q", True), ("11121q", False)]:
            output = []
            play(book, self.folder, ask=lambda _, it=iter(options): next(it), show=output.append)
            self.assertEqual("The roof falls." in " ".join(output), terminal)
            self.assertEqual("current manuscript ends here" in " ".join(output), not terminal)

        final = ("## S17_start\n- Keep it. -> S17_keep\n- Return it. -> S17_return\n"
                 "## S17_keep\nYou lose your friend.\n**The End**\n## S17_return\nShe smiles.\n**The End**")
        self.author.script = [final, "Final note", EMPTY]
        self.generate("all", context_mode="full")
        prompt = self.author.calls[14][0]
        for text in [fourth, "Shared warning", "Terminal only", "central objective"]:
            self.assertIn(text, prompt)
        self.assertNotIn("S18_start", prompt)
        self.generate("all")
        self.assertEqual(len(self.author.calls), 17)
        book, findings = compile_book(self.folder)
        self.assertFalse(findings)
        report = " ".join(ending_report(book))
        self.assertIn("3 terminal passages in 2 scenes; 2 passages link directly", report)
        self.assertIn("(choice selections): 4", report)
        path = self.folder / "scenes/S17.md"
        dangling = final.replace("She smiles.\n**The End**", "She smiles.\n- Next. -> S18_start")
        path.write_bytes(dangling.encode())
        with redirect_stdout(io.StringIO()) as log, self.assertRaisesRegex(ValueError, "manuscript errors"):
            run(self.root, "harbour", "all", "fake", self.author)
        self.assertIn("Broken target: S18_start", log.getvalue())
        self.assertEqual(path.read_bytes(), dangling.encode())

    def test_complete_conflicts_before_client_creation(self):
        import main
        from contextlib import redirect_stderr
        from unittest.mock import patch
        for args in [["--until", "S04"], ["--play"], ["--memory-only"]]:
            with patch("sys.argv", ["main.py", "--adventure", "harbour", "--complete", *args]), \
                    patch("ai.Author") as author, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main.main()
            author.assert_not_called()
