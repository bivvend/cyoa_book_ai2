import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from gamebook.compiler import compile_book

try:
    import pymupdf as pdf
except ImportError:
    pdf = None


def plain(text):
    return " ".join(text.split())


@unittest.skipIf(pdf is None, "install the optional PyMuPDF dependency for PDF verification")
class PrintTests(unittest.TestCase):
    def test_printed_words_pages_and_click_targets(self):
        from gamebook.print_pdf import export_pdf

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "adventures" / "Reed"
            scenes = folder / "scenes"
            scenes.mkdir(parents=True)
            long_choice = ("Otherwise, if you have not crossed the river, ask whether the ferryman "
                           "remembers the traveller who left the **brass key** on the bench.")
            manuscript = ("## S01_start\r\n“Look,” she says.\r\nHere is *rain* and **wind**.\r\n\r\n"
                          "- If you know the way, take the path. -> S01_road\r\n"
                          f"- {long_choice} -> S01_road\r\n\r\n"
                          "## S01_home\nThe house is still.\n\n**The End**\n\n"
                          "## S01_road\n" + "You count the stones by the river. " * 500 +
                          "\n\nSet down the last stone.\n- Return to the ferry. -> S01_start\n"
                          "- Go home. -> S01_home\n- Walk on. -> S02_start\n")
            source = scenes / "S01.md"
            source.write_bytes(manuscript.encode())
            book, findings = compile_book(folder)
            self.assertFalse([f for f in findings if f.severity == "error"])
            # Exercise the normal CLI without credentials; forbid AI imports and network use.
            import main
            args = ["main.py", "--adventure", "Reed", "--pdf", "--seed", "47"]
            with patch.object(main, "__file__", str(Path(tmp) / "main.py")), patch.object(sys, "argv", args), \
                    patch.dict(os.environ, {}, clear=True), patch.dict(sys.modules, {"ai": None, "config": None}), \
                    patch("socket.socket.connect", side_effect=AssertionError("network")), \
                    contextlib.redirect_stdout(io.StringIO()):
                main.main()
            path = folder / "build/gamebook.pdf"
            with pdf.open(path) as first:
                original_links = [[link["page"] for link in page.get_links()] for page in first]
            _, starts = export_pdf(book, folder, 47)
            with pdf.open(path) as doc:
                self.assertEqual(original_links, [[c["page"] for c in p.get_links()] for p in doc])
                self.assertEqual(starts[book.start], 2)
                self.assertEqual(doc[0].get_links()[0]["page"], 1)
                self.assertIn("Adventure Sheet", doc[0].get_text())
                self.assertEqual(doc[0].rect, pdf.Rect(0, 0, 432, 648))
                self.assertGreater(len(doc), len(starts) + 1)
                for pid, p in book.passages.items():
                    begin = starts[pid]
                    end = min([n for n in starts.values() if n > begin] or [len(doc)+1])
                    pages = [doc[n-1] for n in range(begin, end)]
                    extracted = " ".join(pg.get_text(clip=pdf.Rect(0, 58, 432, 586)) for pg in pages)
                    choices = [f"{c.label} Turn to page {starts[c.target]}." for c in p.choices]
                    self.assertEqual(plain(extracted), plain(" ".join([p.body] + choices).replace("*", "")))
                    links = [(pg, link) for pg in pages for link in pg.get_links()]
                    self.assertEqual([link["page"]+1 for pg, link in links], [starts[c.target] for c in p.choices])
                    for (pg, link), label in zip(links, choices):
                        # All wrapped lines, not merely the page number, lie within the link.
                        self.assertEqual(plain(pg.get_textbox(link["from"])), plain(label.replace("*", "")))
                    for n, pg in enumerate(pages, begin):
                        self.assertEqual(pg.get_text(clip=pdf.Rect(0, 610, 432, 648)).strip(), str(n))
                        if n + 1 < end:
                            self.assertIn(f"Continued on page {n+1}.", pg.get_text())
                fonts = doc[1].get_fonts()
                for face in ("Regular", "Italic", "Bold"):
                    self.assertTrue(any(face in f[3] and doc.extract_font(f[0])[3] for f in fonts))
                final = doc[starts["S02_start"]-1]
                self.assertIn("End of this instalment", final.get_text())
                self.assertEqual(final.get_links()[0]["page"], 1)
                self.assertNotRegex(" ".join(pg.get_text() for pg in doc), r"S0\d_")
            self.assertEqual(source.read_bytes(), manuscript.encode())
