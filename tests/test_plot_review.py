import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from ai import Reply
from generation import run
from plot_review import apply_review
from test_generation import OUTLINE, ROOT, ScriptedAuthor


def edit(old, new):
    return {"find": old, "replace": new, "reason": "Give the reader a reason."}


def response(*edits):
    return json.dumps({"edits": edits, "editor_note": "Private editorial comment."})


class PlotReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "adventures" / "sample"
        self.folder.mkdir(parents=True)
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        shutil.copy(ROOT / "example_brief.md", self.root)
        self.draft = "# Harbour\r\n\r\nWait here.\r\nDéjà vu.\nNo ferry."
        self.review = response(edit("Wait here.", "Wait under the clock."), edit("No ferry.", "A bell sounds."))
        self.author = ScriptedAuthor()
        self.author.script = [self.draft, self.review, OUTLINE]

    def generate(self, until="outline", **options):
        run(self.root, "sample", until, "writer", self.author, **options)

    def test_review_between_plot_and_outline_and_model_isolation(self):
        (self.folder/"combat.json").write_text("{}")
        (self.root/"rules.md").write_text("Shared mechanics.")
        with patch.object(self.author, "generate", wraps=self.author.generate) as calls:
            self.generate(review_enabled=True, reviewer="editor")
        self.assertEqual([c.args[0] for c in calls.call_args_list], ["writer", "editor", "writer"])
        prompt = self.author.calls[1][0]
        self.assertIn(self.draft, prompt)
        self.assertIn((self.folder/"brief.md").read_bytes().decode(), prompt)
        self.assertIn("Shared mechanics.", prompt)
        revised = self.draft.replace("Wait here.", "Wait under the clock.").replace("No ferry.", "A bell sounds.")
        self.assertEqual((self.folder/"plot.original.md").read_bytes(), self.draft.encode())
        self.assertEqual((self.folder/"plot.md").read_bytes(), revised.encode())
        self.assertIn(revised, self.author.calls[2][0])
        self.assertNotIn("Wait here.", self.author.calls[2][0])
        self.assertNotIn("Private editorial", self.author.calls[2][0])
        log = [json.loads(line) for line in (self.folder/"usage.jsonl").read_text().splitlines()]
        self.assertEqual([(r["stage"], r["model"]) for r in log],
                         [("plot","writer"), ("review_plot","editor"), ("outline","writer")])
        with self.assertRaisesRegex(ValueError, "fresh adventure"):
            self.generate(review_enabled=True, explicit_review=True)
        self.generate(review_enabled=True)
        self.assertEqual(len(self.author.calls), 3)

    def test_zero_edits_preserve_manual_changes_and_fall_back_to_writer(self):
        self.author.script = [self.draft, response()]
        self.generate("plot", review_enabled=True)
        self.assertEqual((self.folder/"plot.md").read_bytes(), self.draft.encode())
        report = (self.folder/"plot.review.md").read_text()
        self.assertIn("Model: writer", report)
        self.assertIn("Applied: 0", report)
        (self.folder/"plot.md").write_text("Manual version")
        self.author.script = [OUTLINE]
        self.generate(review_enabled=True, reviewer="different")
        self.assertIn("Manual version", self.author.calls[-1][0])
        self.assertEqual(len(self.author.calls),3)

    def test_unsafe_changes_are_reported(self):
        draft = "# A title\r\n\r\nShut. Shut. Take the red rose."
        revised, report = apply_review(draft,response(
            edit("red rose","key"),edit("the red rose","a boat"),edit("Shut.","Open."),
            edit("a title","a mast"),edit("title","room")),"writer")
        self.assertEqual(revised, draft.replace("red rose","key"))
        for why in ("overlaps", "ambiguous", "missing exact anchor", "heading"):
            self.assertIn(why,report)
        revised, report = apply_review(draft,response(edit("","Bad"), edit("rose","word " * 121),
                                                       edit("Take","Take\n\nBuy")), "writer")
        self.assertEqual(revised,draft)
        self.assertIn("Applied: 0. Skipped: 3",report)

    def test_failed_review_retry_or_bypass(self):
        self.author.script = [self.draft, Reply("partial","incomplete"), "invalid JSON"]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.generate("plot", review_enabled=True)
        with self.assertRaisesRegex(ValueError, "retry"):
            self.generate(review_enabled=True)
        with self.assertRaises(ValueError):
            self.generate("plot", review_enabled=True, explicit_review=True)
        self.assertFalse((self.folder/"plot.review.md").exists())
        self.assertEqual((self.folder/"plot.md").read_bytes(),self.draft.encode())
        self.author.script = [OUTLINE]
        self.generate(bypass_review=True)
        self.assertIn(self.draft,self.author.calls[-1][0])

    def test_crash_during_publication_resumes_without_review_request(self):
        from generation import save
        def fail_report(path, value, **kwargs):
            if path.name == "plot.review.md":
                raise OSError("interrupted")
            return save(path,value,**kwargs)
        with patch("generation.save",side_effect=fail_report), self.assertRaises(OSError):
            self.generate("plot",review_enabled=True)
        self.generate()
        self.assertEqual(len(self.author.calls),3)
        self.assertTrue((self.folder/"plot.review.md").exists())

    def test_existing_unreviewed_scenes_block_explicit_review_before_calls(self):
        scenes = self.folder/"scenes"
        scenes.mkdir()
        (scenes/"S01.md").write_text("hand-written")
        with self.assertRaisesRegex(ValueError,"fresh adventure"):
            self.generate("plot",review_enabled=True, explicit_review=True)
        self.assertEqual(self.author.calls,[])
        self.assertFalse((self.folder/"brief.md").exists())
        self.assertEqual((scenes/"S01.md").read_text(),"hand-written")

