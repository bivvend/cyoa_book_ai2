import hashlib
import io
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

try:
    import pymupdf as pdf
except ImportError:
    pdf = None


@unittest.skipIf(pdf is None, "optional PDF dependency")
class PDFImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        samples = random.Random(47).randbytes(1500*1000)
        self.ink = self.folder/"ink.png"
        Image.frombytes("L",(1500,1000),samples).convert("RGB").save(self.ink)
        self.jpeg = self.folder/"paint.jpg"
        Image.new("RGB",(63,91),"coral").save(self.jpeg,quality=82)
        self.hatch = self.folder/"hatch.png"
        lines = Image.new("1",(640,400),1)
        pen = ImageDraw.Draw(lines)
        for x in range(-400,640,4):
            pen.line((x,0,x+400,400),fill=0)
        lines.save(self.hatch)

    def test_encoding_and_reuse(self):
        from gamebook.pdf_images import ImageExport, encode
        exporter = ImageExport("digital")
        with pdf.open() as doc:
            for _ in range(2):
                exporter.insert(doc.new_page(), pdf.Rect(20,20,344,236), self.ink, "interior", mono=True)
            self.assertEqual(len(exporter.cache),1)
            image = doc[0].get_images()[0]
            self.assertEqual(image[0],doc[1].get_images()[0][0])
            self.assertEqual(image[2:4],(810,540))
            self.assertEqual(doc[0].get_image_info()[0]["colorspace"],1)
            self.assertEqual(image[8],"DCTDecode")
            exporter.insert(doc.new_page(),pdf.Rect(0,0,400,600),self.jpeg,"cover")
            jpg = doc[2].get_images()[0]
            self.assertEqual(jpg[2:4],(63,91))
            self.assertEqual(doc.xref_stream_raw(jpg[0]),self.jpeg.read_bytes())
            exporter.insert(doc.new_page(),pdf.Rect(0,0,400,400),self.hatch,"interior")
            self.assertEqual(doc[3].get_images()[0][4],1)

        rgba = Image.new("RGBA",(64,64),(198,42,20,128))
        for kind in ("RGBA", "P"):
            source = self.folder/(kind+".png")
            rgba.convert(kind).save(source)
            v = encode(source,(32,32),"interior",False,85,True,"white")
            with Image.open(io.BytesIO(v.data)) as transformed:
                self.assertEqual(transformed.mode,"RGB")
                self.assertEqual(transformed.getpixel((0,0)),(226,148,137))
            self.assertEqual(encode(source,(64,64),"interior",False,85,False,None).mode,"RGBA")
        rgba.putalpha(255)
        rgba.save(source)
        self.assertEqual(encode(source,(64,64),"cover",False,88,False,None).mode,"RGB")
        with pdf.open() as doc, patch("gamebook.pdf_images.encode",side_effect=ValueError("fixture")):
            exporter.insert(doc.new_page(),pdf.Rect(0,0,100,100),self.ink,"interior")
            self.assertEqual(exporter.fallbacks,1)
            self.assertEqual(doc[0].get_images()[0][2:4],(1500,1000))

    def test_edition_invariants(self):
        from gamebook.compiler import compile_book
        from gamebook.front_pages import FrontPages, cover_pdf
        from gamebook.print_pdf import export_pdf
        folder=self.folder
        scenes=folder/"scenes"
        scenes.mkdir()
        source=scenes/"S01.md"
        source.write_text("## S01_start\n" + "Long enough to span pages. "*300 +
                          "\n- Cross the bridge. -> S01_bridge\n## S01_bridge\nWater rises.\n"
                          "- Return. -> S01_start\n- Go on. -> S02_start")
        book,_=compile_book(folder)
        plan={"title":"Flood","hook":"The river is rising."}
        cover=folder/"cover.pdf"
        cover.write_bytes(cover_pdf(plan,self.jpeg))
        sheet=folder/"sheet.png"
        paper=Image.new("L",(1800,2700),255)
        ImageDraw.Draw(paper).text((100,100),"Notes: keep this sheet.",fill=0)
        paper.save(sheet)
        front=FrontPages(plan,"Read the rules.",cover,sheet,self.jpeg)
        art={p:(self.ink,(1500,1000)) for p in book.passages}
        def hashes():
            return {p:hashlib.sha256(p.read_bytes()).digest() for p in (self.ink,self.jpeg,source,sheet)}
        originals=hashes()
        with patch.dict("os.environ",{},clear=True), patch("socket.socket.connect",side_effect=AssertionError):
            with patch("gamebook.pdf_images.encode",side_effect=AssertionError("original transformed")):
                baseline,expected=export_pdf(book,folder,47,art=art,front=front,quality="original")
            for profile in ("draft","digital","print"):
                path,starts=export_pdf(book,folder,47,art=art,front=front,quality=profile)
                self.assertEqual(starts,expected)
                self.assertIn("illustrated-front-"+profile,path.name)
                with pdf.open(baseline) as before,pdf.open(path) as after:
                    self.assertEqual(len(before),len(after))
                    for a,b in zip(before,after):
                        self.assertEqual(a.get_text(),b.get_text())
                        self.assertEqual([(l["from"],l["page"]) for l in a.get_links()],
                                         [(l["from"],l["page"]) for l in b.get_links()])
                        for x,y in zip(a.get_image_info(),b.get_image_info(),strict=True):
                            for v,w in zip(x["bbox"],y["bbox"]):
                                self.assertAlmostEqual(v,w,delta=.02)
                    sheet_image=after[starts["@sheet"]-1].get_images()[0]
                    self.assertNotEqual(sheet_image[8],"DCTDecode")
                    self.assertEqual(sheet_image[2:4],(900,1350) if profile=="draft" else (1800,2700))
                if profile=="digital":
                    self.assertLess(path.stat().st_size,baseline.stat().st_size)
        self.assertEqual(hashes(),originals)
