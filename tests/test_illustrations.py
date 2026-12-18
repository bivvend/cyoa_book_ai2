import base64
from contextlib import redirect_stdout
from dataclasses import asdict
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from ai import Reply
from gamebook.compiler import compile_book
from illustrations import generate_art, pdf_art, plan_art

ROOT = Path(__file__).resolve().parents[1]
IDS = ["S01_start", "S01_side", "S01_end", "S01_bridge", "S01_boat", "S01_sand"]
SCENE = """## S01_start
Where the river forks.
- Walk down to the boats. -> S01_boat
- Take the hidden path. -> S01_side
## S01_side
An owl opens one eye.
- Go home. -> S01_end
## S01_end
The lamp goes out.

**The End**
## S01_bridge
The bridge is empty.
- Return to the fork. -> S01_start
## S01_boat
White sails catch the wind.
- Cross the bridge. -> S01_bridge
- Follow the sand. -> S01_sand
## S01_sand
Cold air.
- Press on. -> S02_start"""


def selections(ids):
    return Reply(json.dumps({"placements": [dict(passage_id=k, reason="private editor note", prompt="Draw " + k)
                                            for k in ids]}))


def png(width, height):
    out = io.BytesIO()
    Image.new("RGB", (width, height), (90, 55, 42)).save(out, format="PNG")
    return Reply(base64.b64encode(out.getvalue()).decode())


class ArtTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        self.root = Path(temp.name)
        self.folder = self.root / "adventures" / "reed"
        self.source = self.folder / "scenes/S01.md"
        self.source.parent.mkdir(parents=True)
        self.source.write_text(SCENE, encoding="utf-8")
        (self.folder / "plot.md").write_text("Full plot through the distant ending.")
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        self.book = compile_book(self.folder)[0]
        self.author = Mock()
        self.author.image.return_value = png(180, 90)
        self.planfile = self.folder / "illustrations/plan.json"

    def plan(self, count, ids):
        self.author.generate.return_value = selections(ids)
        return plan_art(self.root, self.folder, self.book, self.author, count=count, style="pen_ink",
                        model="mock", settings=dict(model="mock-image", size="1536x1024", quality="medium"), rates={})

    def generate(self, **kw):
        return generate_art(self.root, self.folder, self.book, self.author, **kw)

    def test_live_book_publishes_only_selected_art_and_reuses_session(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("Install requirements-api.txt for HTTP tests")
        from gamebook.api import create_app
        from gamebook.session import GameSession

        self.plan(2, ["S01_start", "S01_side"])
        self.generate()
        files = pdf_art(self.root, self.folder, self.book)
        from replay_build import EMPTY
        from state_plan import plan_state
        from test_generation import ScriptedAuthor
        (self.folder / "brief.md").write_text("A river crossing.")
        (self.folder / "outline.json").write_text(json.dumps({"opening": EMPTY, "scenes": [{"id": "S01"}]}))
        plan_state(self.root, self.folder, self.book, author=ScriptedAuthor(), model="test")
        session = GameSession(self.book, self.folder, save_pending=False)
        with TestClient(create_app(session, folder=self.folder, save_root=self.root / "saves")) as client:
            title = client.get("/api/game").json()
            first = client.post("/api/begin", json={"revision": title["revision"]}).json()
            self.assertEqual(client.get("/play").status_code, 200)
            self.assertEqual(client.get("/api/game").json(), first)
            self.assertGreater(first["revision"], title["revision"])
            url = first["illustration"]
            self.assertTrue(url.startswith("/api/illustrations/"))
            image = client.get(url)
            self.assertEqual(image.headers["content-type"], "image/png")
            self.assertEqual(image.content, files["S01_start"][0].read_bytes())
            for name in ("request.json", "plan.json", "S01_side", "state.json", "../scenes/S01.md"):
                self.assertEqual(client.get("/api/illustrations/" + name).status_code, 404)

            choice = dict(choice_id="S01_start:2", revision=first["revision"])
            side = client.post("/api/choice", json=choice).json()
            self.assertEqual(side["section"], "S01_side")
            self.assertNotEqual(side["illustration"], url)
            self.assertEqual(client.get(side["illustration"]).status_code, 200)
            self.assertEqual(client.post("/api/choice", json=choice).status_code, 409)
            self.assertEqual(client.get("/api/game").json(), side)
            ending = client.post("/api/choice", json=dict(choice_id="S01_side:1", revision=side["revision"])).json()
            self.assertTrue(ending["ended"])
            self.assertIsNone(ending["illustration"])
            self.assertFalse(ending["choices"])
            self.assertFalse(session.save.exists())

    def test_proof_resume_extend_versions(self):
        self.plan(4, IDS[:4])
        self.author.image.assert_not_called()
        self.plan(4, [])
        self.author.generate.assert_called_once()
        self.generate(limit=1)
        self.assertEqual(self.author.image.call_count, 1)
        self.author.image.side_effect = RuntimeError("ambiguous network failure")
        with self.assertRaisesRegex(RuntimeError, "stopped without retry"):
            self.generate(limit=2)
        self.assertEqual(self.author.image.call_count, 2)
        self.author.image.side_effect = None
        self.generate()
        self.generate()
        self.assertEqual(self.author.image.call_count, 5)
        originals = {p:p.read_bytes() for p in self.folder.rglob("image.png")}
        self.assertEqual(len(originals), 4)
        self.plan(6, IDS[4:])
        self.assertEqual(len(json.loads(self.author.generate.call_args.args[2])["retained"]), 4)
        with self.assertRaisesRegex(ValueError, "drop placements"):
            self.plan(2, [])
        self.generate()
        self.assertEqual(self.author.image.call_count, 7)
        request = self.author.image.call_args.args[0]
        self.assertNotIn("private editor note", request["prompt"])
        self.assertIn("Original monochrome", request["prompt"])
        self.assertTrue(any(json.loads(p.read_text()) == request for p in self.folder.rglob("request.json")))
        (self.root / "prompts/art_styles/pen_ink.md").write_text("New ink treatment.")
        self.generate()
        self.assertEqual(self.author.image.call_count, 7)
        self.assertFalse(pdf_art(self.root, self.folder, self.book))
        self.generate(only=IDS[0], regenerate=True)
        self.assertEqual(self.author.image.call_count, 8)
        self.assertEqual(list(pdf_art(self.root, self.folder, self.book)), IDS[:1])
        self.assertEqual(originals, {p:p.read_bytes() for p in originals})

    def test_invalid_and_zero_budgets(self):
        self.plan(0, [])
        self.generate()
        self.author.generate.assert_not_called()
        for ids in ([IDS[0],IDS[0]], ["S02_start"]):
            with self.assertRaises(ValueError):
                self.plan(2, ids)
        with self.assertRaises(ValueError):
            self.plan(-1, [])
        self.plan(4, IDS[:4])
        plan = json.loads(self.planfile.read_bytes())
        plan["placements"][3]["passage_id"] = "S02_start"
        self.planfile.write_text(json.dumps(plan))
        with self.assertRaises(ValueError):
            self.generate(limit=1)
        self.author.image.assert_not_called()

    def test_large_context_shortlists_then_reads_exact_passages(self):
        self.author.generate.side_effect = [ValueError("Model context length exceeded"),
                                           selections([IDS[-1]]), selections([IDS[-1]])]
        self.plan(1, [])
        payloads = [json.loads(c.args[2]) for c in self.author.generate.call_args_list]
        self.assertEqual(len(payloads[1]["index"]), 6)
        self.assertEqual([p["body"].strip() for p in payloads[2]["passages"]], ["Cold air."])
        self.author.image.assert_not_called()

    def test_illustrated_pdf_pagination_and_partial_sets(self):
        try:
            import pymupdf as pdf
        except ImportError:
            self.skipTest("Optional PDF dependency not installed")
        from gamebook.print_pdf import export_pdf
        # Long text near a page boundary; labels and sheet conditions must not change.
        self.source.write_text(SCENE.replace("An owl opens one eye.", "An owl opens one eye. " * 86))
        self.book = compile_book(self.folder)[0]
        src = self.source.read_bytes()
        narrative = asdict(self.book)
        save = self.folder / "saves/progress.json"
        save.parent.mkdir()
        save.write_bytes(b'{"fixture":1}')
        self.plan(4, IDS[:4])
        self.author.image.side_effect = [png(180,90), png(120,110), png(100,180), png(320,100)]
        self.generate(limit=1)
        with patch.dict("os.environ", {}, clear=True), patch("socket.socket.connect", side_effect=AssertionError):
            plain, _ = export_pdf(self.book,self.folder,47)
            unchanged = plain.read_bytes()
            partial, _ = export_pdf(self.book,self.folder,47,art=pdf_art(self.root,self.folder,self.book))
            self.assertNotEqual(plain, partial)
            with pdf.open(partial) as d:
                self.assertEqual(sum(len(pg.get_image_info()) for pg in d), 1)
            self.generate()
            art = pdf_art(self.root,self.folder,self.book)
            for seed in (47, 13):
                path, pages = export_pdf(self.book,self.folder,seed,art=art)
                with pdf.open(path) as doc, pdf.open(plain) as plain_doc:
                    self.assertGreater(len(doc),len(plain_doc))
                    for pid, passage in self.book.passages.items():
                        start = pages[pid]
                        end = min(n for n in pages.values() if n > start)
                        group = [doc[n-1] for n in range(start,end)]
                        pictures = [(page,pic) for page in group for pic in page.get_image_info()]
                        self.assertEqual(len(pictures), int(pid in art))
                        for page, pic in pictures:
                            rect = pdf.Rect(pic["bbox"])
                            self.assertAlmostEqual(rect.width/rect.height, pic["width"]/pic["height"], places=4)
                            self.assertTrue(page.rect.contains(rect))
                            self.assertEqual(page.number + 1, start)
                            if pid == IDS[0]:
                                self.assertGreater(rect.width, 380)
                            body_words = [w for w in page.get_text("words") if 58 <= w[1] < 585]
                            self.assertTrue(body_words)
                            self.assertGreater(min(w[1] for w in body_words), rect.y1)
                            for line in page.get_text("words"):
                                self.assertFalse(rect.intersects(pdf.Rect(line[:4])))
                        self.assertEqual([link["page"]+1 for page in group for link in page.get_links()],
                                         [pages[c.target] for c in passage.choices])
                        texts = " ".join(page.get_text() for page in group)
                        for c in passage.choices:
                            self.assertIn(f"Turn to page {pages[c.target]}.", " ".join(texts.split()))
                        if pid == "S01_side":
                            self.assertEqual(texts.count("opens"),86)
            self.assertEqual(plain.read_bytes(), unchanged)
        self.assertEqual(self.source.read_bytes(),src)
        self.assertEqual(save.read_bytes(), b'{"fixture":1}')
        self.assertEqual(asdict(compile_book(self.folder)[0]), narrative)
        # A corrupt proof does not block the remaining illustrations.
        art[IDS[0]][0].write_bytes(b"broken")
        self.assertEqual(len(pdf_art(self.root,self.folder,self.book)),3)

    def test_cli_zero_shortfall_and_explicit_replan(self):
        import main
        import sys
        def invoke(*args):
            with patch.object(main, "__file__", str(self.root / "main.py")), \
                    patch.object(sys, "argv", ["main.py", "--adventure", "reed", *args]):
                main.main()

        with patch("ai.Author", return_value=self.author), patch("socket.socket.connect", side_effect=AssertionError):
            invoke("--plan-art", "--count", "0", "--style", "muted_watercolour")
            self.author.generate.assert_not_called()
            self.author.generate.return_value = selections(IDS)
            invoke("--plan-art", "--count", "8")
            self.assertEqual(len(json.loads(self.planfile.read_bytes())["placements"]), 6)
            invoke("--plan-art")
            self.author.generate.assert_called_once()
            invoke("--generate-art", "--limit", "1")
            self.assertEqual(self.author.image.call_count,1)
            self.assertIn("watercolour",self.author.image.call_args.args[0]["prompt"])
            invoke("--plan-art", "--count", "0", "--replan")
            self.assertEqual(len(list(self.folder.rglob("image.png"))),1)
            self.assertEqual(json.loads(self.planfile.read_bytes())["placements"],[])
            if __import__("importlib.util").util.find_spec("pymupdf"):
                with patch.dict(sys.modules, {"ai": None, "config": None}):
                    invoke("--pdf", "--illustrated")
                self.assertTrue((self.folder/"build/gamebook-illustrated.pdf").exists())
