import base64
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw
from ai import Reply
from front_matter import generate_front, plan_front
from gamebook.compiler import compile_book

try:
    import pymupdf as pdf
except ImportError:
    pdf = None

ROOT = Path(__file__).resolve().parents[1]


def picture():
    image = Image.new("RGB", (300,450), "#c9dfda")
    draw = ImageDraw.Draw(image)
    draw.polygon([(0,340),(100,190),(165,260),(220,155),(300,220),(300,450),(0,450)], fill="#173e41")
    draw.ellipse((180,90,235,145),fill="#e69a53")
    out = io.BytesIO()
    image.save(out,"PNG")
    return Reply(base64.b64encode(out.getvalue()).decode())


class FrontTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        self.author = Mock()
        self.author.image.return_value = picture()

    def fixture(self, name, money):
        folder = self.root / "adventures" / name
        (folder / "scenes").mkdir(parents=True)
        possessions = ["3 crowns", "2 pennies"] if money else ["Survey log"]
        body = ("You count three crowns and two pennies." if money else "You carry your survey log.")
        source = ("## S01_start\n" + body + " Your pack is lost.\n- Follow the trail. -> S01_trail\n"
                  "## S01_trail\nIf you helped the keeper, record a whistle. The glider might be for sale later.\n"
                  "- Go onward. -> S02_start")
        (folder / "scenes/S01.md").write_text(source, encoding="utf-8")
        for file, value in [("brief.md","Brief " + name),("plot.md","Private plot"),("outline.json",
                            json.dumps({"scenes":[{"id":"S01"},{"id":"S02"}]}))]:
            (folder / file).write_text(value)
        book, _ = compile_book(folder)
        response = dict(title="Editor's choice",subtitle="A solo adventure",hook=body,how_to_play=
                        "Read the opening and choose one applicable option. Follow its printed reference or tap the link. "
                        "Print the following sheet or use plain paper.", cover_prompt="A trail in morning light.",
                        sheet_prompt="Trail crossing a corner.", areas=[
                            dict(name="Purse" if money else "Equipment", weight=2, entries=possessions),
                            dict(name="Field notes", weight=1, entries=[])])
        self.author.generate.return_value = Reply(json.dumps(response))
        plan = plan_front(self.root,folder,book,self.author,"mock",dict(model="mock-image",size="1024x1536",
                          quality="medium"),{}, title=name + ": The Long Way Beyond the Last Bridge")
        payload = json.loads(self.author.generate.call_args.args[2])
        self.assertEqual(payload["opening"]["body"], book.passages[book.start].body)
        self.assertIn("record a whistle",str(payload["written_mechanics"]["S01_trail"]))
        self.assertEqual(payload["plot"],"Private plot")
        self.assertNotIn("how_to_play",plan)
        self.assertEqual(plan["areas"][0]["entries"],possessions)
        return folder, book

    def test_endpaper_uses_only_current_unlettered_cover_or_local_override(self):
        from gamebook.cover import endpaper_art

        folder, _ = self.fixture("Endpaper", False)
        front = folder / "front_matter"
        generate_front(self.root, folder, self.author, "sheet")
        self.assertIsNone(endpaper_art(folder))
        generate_front(self.root, folder, self.author, "cover")
        self.assertEqual(endpaper_art(folder), next((front / "assets/cover").glob("*/image.png")))
        path = front / "plan.json"
        plan = json.loads(path.read_text())
        plan["cover_prompt"] = "Changed subject"
        path.write_text(json.dumps(plan))
        self.assertIsNone(endpaper_art(folder))
        override = front / "cover_art.png"
        override.write_bytes(base64.b64decode(picture().text))
        self.assertEqual(endpaper_art(folder), override)
        path.unlink()
        self.assertEqual(endpaper_art(folder), override)
        override.write_bytes(b"not a PNG")
        self.assertIsNone(endpaper_art(folder))

    def test_resume_edits_local_override_and_independent_cache(self):
        folder,book = self.fixture("Copper Harbour", True)
        base = folder / "front_matter"
        self.author.image.side_effect = [picture(), RuntimeError("connection lost")]
        with self.assertRaisesRegex(RuntimeError,"without retry"):
            generate_front(self.root,folder,self.author)
        self.assertEqual(len(list((base/"assets/cover").rglob("image.png"))),1)
        self.author.image.side_effect = None
        generate_front(self.root,folder,self.author)
        self.assertEqual(self.author.image.call_count,3)
        how = base/"how_to_play.md"
        how.write_text("Edited introduction.")
        plan = plan_front(self.root,folder,book,self.author,"mock",{}, {},title="Changed title")
        plan["areas"][0]["entries"] = ["4 crowns"]
        path = base/"plan.json"
        path.write_text(json.dumps(plan))
        generate_front(self.root,folder,self.author)
        self.assertEqual(self.author.image.call_count,3)
        self.assertEqual(how.read_text(),"Edited introduction.")
        self.author.generate.assert_called_once()
        plan["cover_prompt"] += " A new viewpoint."
        path.write_text(json.dumps(plan))
        generate_front(self.root,folder,self.author)
        self.assertEqual(self.author.image.call_count,3)
        generate_front(self.root,folder,self.author,"cover",True)
        self.assertEqual(len(list((base/"assets/cover").rglob("image.png"))),2)
        (base/"sheet_art.png").write_bytes(base64.b64decode(picture().text))
        generate_front(self.root,folder,self.author,"sheet",True)
        self.assertEqual(self.author.image.call_count,4)

    @unittest.skipIf(pdf is None,"PDF dependency not installed")
    def test_front_pages_in_both_settings_and_all_destinations(self):
        from gamebook.front_pages import compose
        from gamebook.print_pdf import export_pdf
        for name,money in [("Copper Harbour",True),("Ice Observatory",False)]:
            folder,book = self.fixture(name,money)
            base = folder/"front_matter"
            # One book without paid artwork; one with independent local overrides.
            art = folder/"proof.png"
            art.write_bytes(base64.b64decode(picture().text))
            if money:
                for kind in ("cover","sheet"):
                    shutil.copy(art,base/(kind+"_art.png"))
            with patch.dict("sys.modules", {"config":None,"ai":None}), patch("socket.socket.connect",side_effect=AssertionError):
                front = compose(self.root,folder)
                path,starts = export_pdf(book,folder,47,art={book.start:(art,(300,450))},front=front)
                with Image.open(front.sheet) as image:
                    self.assertEqual(image.size,(1800,2700))
                    self.assertEqual(image.mode,"L")
                    self.assertAlmostEqual(image.info["dpi"][0],300,places=1)
                    self.assertEqual(image.getpixel((0,0)),255)
                with pdf.open(path) as doc, pdf.open(folder/"build/adventure-sheet.pdf") as printable:
                    self.assertEqual(doc.metadata["title"],front.plan["title"])
                    self.assertEqual(starts[book.start],4)
                    self.assertEqual(len(printable),1)
                    self.assertAlmostEqual(printable[0].rect.width,595.28,places=1)
                    sheet_page = doc[starts["@sheet"]-1]
                    self.assertEqual(sheet_page.get_image_info(hashes=True)[0]["digest"],
                                     printable[0].get_image_info(hashes=True)[0]["digest"])
                    self.assertEqual(pdf.Pixmap(str(front.sheet)).digest,sheet_page.get_image_info(hashes=True)[0]["digest"])
                    self.assertEqual([link["page"]+1 for link in doc[1].get_links()],[3,4])
                    self.assertIn("Begin on page 4", " ".join(doc[1].get_text().split()))
                    self.assertIn(front.plan["title"]," ".join(doc[0].get_text().split()))
                    self.assertNotIn("1", doc[0].get_text().split())
                    self.assertEqual(len(doc[3].get_image_info()),1)
                    for pid,p in book.passages.items():
                        pg=doc[starts[pid]-1]
                        for link,c in zip(pg.get_links(),p.choices,strict=True):
                            self.assertEqual(link["page"]+1,starts[c.target])
                            self.assertIn(f"Turn to page {starts[c.target]}."," ".join(pg.get_text().split()))
                    self.assertEqual(doc[-1].get_links()[0]["page"]+1,4)
            self.author.image.assert_not_called()

    @unittest.skipIf(pdf is None,"PDF dependency not installed")
    def test_overflow_reported_old_sheet_retained(self):
        from gamebook.front_pages import compose
        folder,_ = self.fixture("Station",False)
        compose(self.root,folder,sheet_only=True)
        output = folder/"build/adventure-sheet.png"
        original = output.read_bytes()
        path = folder/"front_matter/plan.json"
        plan=json.loads(path.read_bytes())
        plan["areas"][0]["entries"]=["Overflow " * 180]
        path.write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError,"overflows"):
            compose(self.root,folder,sheet_only=True)
        self.assertEqual(output.read_bytes(),original)

    @unittest.skipIf(pdf is None,"PDF dependency not installed")
    def test_cli_reprint_without_client_and_long_intro_shifts_links(self):
        import main
        import sys
        folder,book = self.fixture("Night Watch",False)
        def command(*args):
            with patch.object(main,"__file__",str(self.root/"main.py")), patch.object(sys,"argv",
                    ["main.py","--adventure",folder.name,*args]):
                main.main()
        with patch("ai.Author", return_value=self.author):
            command("--plan-front","--title","A Different Watch")
            command("--generate-front-art","--only","cover")
            command("--generate-front-art")
        self.author.generate.assert_called_once()
        self.assertEqual(self.author.image.call_count,2)
        base = folder/"front_matter"
        how = base/"how_to_play.md"
        how.write_text("Read the opening before choosing your way.\n\n" * 85)
        plan_path = base/"plan.json"
        plan = json.loads(plan_path.read_bytes())
        plan.update(sheet_paper="Letter",running_title="Watch",byline="E. North")
        plan_path.write_text(json.dumps(plan))
        before = {p:p.read_bytes() for p in [how,plan_path,folder/"scenes/S01.md"]}
        with patch.dict(sys.modules,{"ai":None,"config":None}), patch.dict("os.environ",{},clear=True):
            command("--export-sheet")
            command("--pdf","--front-matter")
        with pdf.open(folder/"build/gamebook-front.pdf") as doc:
            sheet, start = [l["page"] for pg in doc for l in pg.get_links()][:2]
            self.assertGreater(sheet,2)
            self.assertEqual(start,sheet+1)
            self.assertEqual(doc[-1].get_links()[0]["page"],start)
            self.assertIn("Watch",doc[start].get_text())
            self.assertIn("E. North",doc[0].get_text())
        with pdf.open(folder/"build/adventure-sheet.pdf") as doc:
            self.assertEqual(tuple(doc[0].rect),(0,0,612,792))
        self.assertEqual(before,{p:p.read_bytes() for p in before})
