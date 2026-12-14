from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from ai import Reply
from generation import run, writer_input
from usage import estimate


ROOT = Path(__file__).resolve().parents[1]
OUTLINE = json.dumps({"scenes": [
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
SCRIPT = [PLOT, OUTLINE, "## S01_talk\r\nFirst manuscript\n## S01_shop", "First note", MEMORY,
          "Second manuscript\r\nLast line.", "Second note", EMPTY, "Third manuscript", "Third note", EMPTY]


class ScriptedAuthor:
    def __init__(self):
        self.script = list(SCRIPT)
        self.calls = []

    def generate(self, model, instructions, prompt, *, structured, on_poll=None):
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
        self.folder = self.root / "adventures" / "tooth"
        self.author = ScriptedAuthor()

    def generate(self, until="S03", **options):
        with redirect_stdout(io.StringIO()):
            run(self.root, "tooth", until, "fake-model", self.author, **options)

    def test_full_run_and_context(self):
        self.generate()
        ids = ["S01", "S02", "S03"]
        expected = {"brief.md", "plot.md", "outline.json", "usage.jsonl"} | {
            f"{folder}/{sid}.md" for sid in ids for folder in ["scenes", "scene_notes"]} | {f"memory/{sid}.json" for sid in ids}
        self.assertEqual(expected, {p.relative_to(self.folder).as_posix()
                                    for p in self.folder.rglob("*") if p.is_file()})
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
        self.author.script[1] = '{"scenes":[]}'
        with self.assertRaisesRegex(ValueError, "four scenes"):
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
