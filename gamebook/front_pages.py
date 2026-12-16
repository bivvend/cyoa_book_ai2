"""Offline cover typography, writable sheet composition and front-page packaging."""
from dataclasses import dataclass
from html import escape
import io
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageChops, ImageFilter, ImageOps
import pymupdf as pdf

from front_matter import front_asset, load_plan
from .print_pdf import PAGE
from .rulebook import reader_rules


def publish(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        name.write_bytes(data)
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def lettering(page, rect, html, *, minimum_scale=1):
    css = "body,p { font-family:serif; margin:0; line-height:1.15 }"
    spare, _ = page.insert_htmlbox(rect, html, css=css, scale_low=minimum_scale)
    if spare < 0:
        raise ValueError("Front-page text overflows: shorten the title, headings or starting entries.")


def cover_pdf(plan, artwork, images=None):
    with pdf.open() as doc:
        page = doc.new_page(width=PAGE.width, height=PAGE.height)
        page.draw_rect(PAGE, fill=(.09,.13,.17), color=None)
        if artwork:
            if images is None:
                page.insert_image(PAGE, filename=str(artwork), keep_proportion=True)
            else:
                images.insert(page, PAGE, artwork, "cover", background=(23,33,43))
        parts = []
        for key, size in [("title", 35), ("subtitle", 17), ("byline", 13)]:
            if plan.get(key):
                parts.append(f'<p style="font-size:{size}pt;color:white;text-align:center">'
                             f'{escape(plan[key])}</p>')
        panel = pdf.Rect(0, 0, PAGE.width, 180)
        page.draw_rect(panel, color=None, fill=(.08,.11,.14), fill_opacity=.93)
        lettering(page, pdf.Rect(26, 24, 406, 162), "".join(parts), minimum_scale=.60)
        doc.set_metadata({"title": plan["title"]})
        doc.subset_fonts()
        return doc.tobytes(garbage=4, deflate=True)


def sheet_png(plan, artwork, *, combat=False):
    # Compose in print points, then rasterise once at final resolution.
    with pdf.open() as doc:
        page = doc.new_page(width=PAGE.width, height=PAGE.height)
        if artwork:
            with Image.open(artwork) as source:
                ink = ImageOps.grayscale(source).point(lambda value: 0 if value < 120 else 255)
                # Hollow out solid dark regions; preserve delicate lines even on a toner-heavy override.
                core = ImageOps.invert(ink.filter(ImageFilter.MaxFilter(7)))
                ink = ImageChops.lighter(ink, core).convert("1")
                stream = io.BytesIO()
                ink.save(stream, format="PNG")
            page.insert_image(pdf.Rect(12,12,420,636), stream=stream.getvalue())
        page.draw_rect(pdf.Rect(32,25,400,623), color=None, fill=(1,1,1))
        lettering(page, pdf.Rect(39,30,393,70),
                  f'<p style="text-align:center;font-size:18pt"><b>{escape(plan["title"])}</b></p>',
                  minimum_scale=.7)
        lettering(page, pdf.Rect(39,73,393,96), '<p style="text-align:center;font-size:13pt">Adventure Sheet</p>')
        y, bottom, pitch = 103, 612, 21.5
        if combat:
            for x, title in [(185,"Initial"), (293,"Current")]:
                lettering(page, pdf.Rect(x,y,x+93,y+18), f"<p><b>{title}</b></p>")
            y += 18
            for attribute in ("SKILL", "ENDURANCE", "FORTUNE"):
                lettering(page, pdf.Rect(40,y,180,y+20), f"<p><b>{attribute}</b></p>")
                for x in (185, 293):
                    page.draw_line((x,y+16),(x+88,y+16),color=(.4,.4,.4),width=.5)
                y += pitch
            for label in ("Provisions", "Combat notes"):
                lettering(page, pdf.Rect(40,y,164,y+20), f"<p>{label}</p>")
                page.draw_line((136,y+15),(391,y+15),color=(.4,.4,.4),width=.5)
                y += pitch
            y += 5
        areas = plan["areas"]
        heights = []
        for area in areas:
            # Starting entries each get their own line(s), so they can be crossed out.
            height = 21 + pitch * len(area["entries"])
            heights.append(height)
        remaining = int((bottom-y-sum(heights)) // pitch)
        if remaining < len(areas):
            raise ValueError("Adventure Sheet overflows: leave room for a writing line in each area")
        weights = sum(a["weight"] for a in areas)
        extras = remaining - len(areas)
        shares = [extras * a["weight"] / weights for a in areas]
        rows = [1 + int(s) for s in shares]
        for i in sorted(range(len(rows)), key=lambda i: shares[i] % 1, reverse=True)[:remaining-sum(rows)]:
            rows[i] += 1
        for area, count in zip(areas, rows):
            lettering(page, pdf.Rect(40,y,392,y+20),
                      f'<p style="font-size:12pt"><b>{escape(area["name"])}</b></p>')
            y += 21
            for entry in area["entries"]:
                lettering(page, pdf.Rect(42,y,390,y+pitch),
                          f'<p style="font-size:10pt">{escape(entry)}</p>')
                y += pitch
            for _ in range(count):
                page.draw_line((41,y+pitch-5), (391,y+pitch-5), color=(.6,.6,.6), width=.45)
                y += pitch
        pix = page.get_pixmap(dpi=300, colorspace=pdf.csGRAY)
        return pix.tobytes("png")


def get_art(root, folder, plan, kind):
    _, path, status = front_asset(root, folder, plan, kind)
    if not path:
        print(f"Warning: {kind}: {status}; using local typography without artwork.")
    return path


@dataclass
class FrontPages:
    plan: dict
    how: str
    cover: Path
    sheet: Path
    artwork: Path | None = None


def compose(root, folder, *, sheet_only=False):
    plan = load_plan(folder)
    build = folder / "build"
    papers = {"A4": (595.28, 841.89), "Letter": (612, 792)}
    paper = plan.get("sheet_paper", "A4")
    if paper not in papers:
        raise ValueError("sheet_paper must be A4 or Letter")
    sheet = build / "adventure-sheet.png"
    data = sheet_png(plan, get_art(root, folder, plan, "sheet"), combat=bool(reader_rules(folder)))
    publish(sheet, data)
    with pdf.open() as doc:
        width, height = papers[paper]
        page = doc.new_page(width=width, height=height)
        x, y = (page.rect.width-PAGE.width)/2, (page.rect.height-PAGE.height)/2
        page.insert_image(pdf.Rect(x,y,x+PAGE.width,y+PAGE.height), stream=data)
        doc.set_metadata({"title": plan["title"] + " - Adventure Sheet"})
        printable = build / "adventure-sheet.pdf"
        publish(printable, doc.tobytes(garbage=4, deflate=True))
    print(sheet, printable, sep="\n")
    if sheet_only:
        return
    how = (folder / "front_matter/how_to_play.md").read_text(encoding="utf-8-sig").strip()
    if not how:
        raise ValueError("Empty how_to_play.md")
    cover = build / "cover.pdf"
    artwork = get_art(root, folder, plan, "cover")
    publish(cover, cover_pdf(plan, artwork))
    print(cover)
    return FrontPages(plan, how, cover, sheet, artwork)
