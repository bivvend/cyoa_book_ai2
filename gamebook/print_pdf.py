"""Typeset the compiled graph locally using MuPDF's embedded serif font family."""
from dataclasses import dataclass
from html import escape
import io
import os
import random
import re
import tempfile
from pathlib import Path

import pymupdf as pdf

from .rulebook import reader_rules


PAGE = pdf.Rect(0, 0, 432, 648)
LEFT, RIGHT, TOP, BOTTOM = 45, 387, 62, 585
CSS = """
body, p { margin: 0; font-family: serif; font-size: 11pt; line-height: 1.3; color: #242322 }
td, th { border: .5pt solid #999; padding: 3pt; text-align:left }
.indent { text-indent: 11pt }
.choice { color: #493326 }
.cover { font-size: 30pt; font-weight: bold }
.heading { font-size: 20pt; font-weight: bold }
.running, .folio { font-size: 9pt; text-align: center; color: #54504b }
"""


@dataclass
class Block:
    html: str
    target: str = ""
    gap: int = 0
    rule: bool = False


def inline(text):
    text = escape(text, quote=False)
    for marker, tag in [("***", "bi"), ("**", "b"), ("*", "i"),
                        ("___", "bi"), ("__", "b"), ("_", "i")]:
        delimiter = re.escape(marker)
        pattern = delimiter + r"(?=\S)(.+?)(?<=\S)" + delimiter
        if marker.startswith("_"):
            pattern = r"(?<!\w)" + pattern + r"(?!\w)"
        opening, closing = ("<b><i>", "</i></b>") if tag == "bi" else (f"<{tag}>", f"</{tag}>")
        text = re.sub(pattern, lambda m: opening + m[1] + closing, text)
    return text


def prose(markdown):
    blocks = []
    lines = []
    blanks = 0

    def finish():
        nonlocal blanks
        if lines:
            cls = "indent" if blocks else "first"
            blocks.append(Block(f'<p class="{cls}">{inline(" ".join(lines))}</p>',
                                gap=8 if blanks > 1 and blocks else 0))
            lines.clear()
            blanks = 0

    for line in markdown.splitlines():
        if not line.strip():
            finish()
            blanks += 1
        else:
            if re.match(r"^\s*[-*+]\s+", line):
                finish()
            lines.append(line.strip())
    finish()
    return blocks


def turn(label, target, refs, first):
    page = refs.get(target, 2)
    return Block(f'<p class="choice">{inline(label)}&nbsp;Turn&nbsp;to&nbsp;page&nbsp;{page}.</p>',
                 target, 14 if first else 5, first)


def rule_blocks(markdown):
    """Render the rulebook's headings, pipe tables, lists and prose without paraphrase."""
    blocks = []
    for group in re.split(r"\n\s*\n", markdown.strip().replace("\r\n", "\n")):
        lines = group.splitlines()
        if lines[0].startswith("|"):
            rows = []
            for n, line in enumerate(lines):
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                    continue
                tag = "th" if n == 0 else "td"
                rows.append("<tr>" + "".join(f"<{tag}>{inline(cell)}</{tag}>" for cell in cells) + "</tr>")
            blocks.append(Block('<table style="border-collapse:collapse;font-size:10pt">' +
                                "".join(rows) + "</table>", gap=7))
        elif match := re.fullmatch(r"(#{1,3}) (.+)", group):
            size = {1: 20, 2: 16, 3: 13}[len(match[1])]
            blocks.append(Block(f'<p style="font-size:{size}pt"><b>{inline(match[2])}</b></p>', gap=9))
        elif re.match(r"(?:- |1\. )", group):
            blocks.extend(Block(f"<p>{inline(line)}</p>", gap=3) for line in lines)
        else:
            blocks.append(Block(f"<p>{inline(' '.join(lines))}</p>", gap=5))
    return blocks


def sections(book, order, refs, front=None, rule_text=None, paper=None):
    if front:
        yield "@cover", []
        blocks = [Block(f'<p class="heading">{escape(front.plan["title"])}</p>'),
                  Block(f'<p><i>{escape(front.plan["hook"])}</i></p>', gap=12)]
        instructions = prose(front.how)
        instructions[0].gap = 12
        blocks.extend(instructions)
        destinations = [("Adventure Sheet &mdash; page", "@sheet"), ("Begin on page", book.start)]
        if rule_text:
            destinations.insert(0, ("Reader rules &mdash; page", "@rules"))
        for label, target in destinations:
            blocks.append(Block(f'<p class="choice">{label}&nbsp;{refs.get(target, 1)}.</p>', target, 10))
        yield "@intro", blocks
        if not paper:
            yield "@sheet", []
    else:
        cover = [Block(f'<p class="cover">{escape(book.title)}</p>', gap=95),
                     Block("<p>Keep an Adventure Sheet for your money, possessions, knowledge and keywords. "
                           "Choose the options that apply to you and follow their page references.</p>", gap=24),
                     turn("Begin the adventure.", book.start, refs, True)]
        if rule_text:
            cover.insert(-1, turn("Read the rules.", "@rules", refs, False))
        if paper:
            cover[-1] = turn("Prepare your Adventure Sheet.", "@sheet", refs, True)
        yield None, cover
    if paper:
        setup = [Block('<p class="heading">Adventure Sheet</p>')]
        setup.extend(Block(f"<p>{escape(line)}</p>", gap=10) for line in paper.setup())
        setup.append(turn("Begin the adventure.", book.start, refs, True))
        yield "@sheet", setup
    if rule_text:
        yield "@rules", rule_blocks(rule_text)
    first_in_scene = {}
    for p in book.passages.values():
        first_in_scene.setdefault(p.scene, p.id)
    for scene in book.scenes:
        entry = scene.id + "_start"
        if entry in book.passages:
            first_in_scene[scene.id] = entry
    preambles = {first_in_scene[s.id]: s.preamble for s in book.scenes if s.id in first_in_scene}
    for pid in order:
        p = book.passages[pid]
        preamble = preambles.get(pid, "")
        preamble = re.sub(r"(?m)^#\s+(?:" + re.escape(p.scene) + r"\s+[—–-]\s+)?", "", preamble)
        blocks = prose(preamble) + prose(p.body)
        if paper:
            blocks.extend(Block(f"<p><i>{escape(line)}</i></p>", gap=8) for line in paper.entry(pid))
        blocks.extend(turn(paper.choice(pid, c) if paper else c.label, c.target, refs, i == 0)
                      for i, c in enumerate(p.choices))
        yield pid, blocks
    for target in book.continuations:
        yield target, [Block('<p class="heading">End of this instalment</p>'),
                       Block("<p>The next scene has not yet been written. Keep your Adventure Sheet "
                             "if you wish to continue when it is ready.</p>", gap=12),
                       turn("Begin again.", book.start, refs, True)]


def layout(book, order, refs, writer=None, art=None, front=None, rule_text=None, paper=None):
    pictures = []
    starts, links, rules = {}, [], []
    page = 0
    device = None

    def small(text, y, cls):
        story = pdf.Story(f'<p class="{cls}">{escape(text)}</p>', user_css=CSS)
        more, _ = story.place(pdf.Rect(LEFT, y, RIGHT, y + 32))
        if more and front:
            raise ValueError("Running title overflows: set a shorter running_title in the front plan")
        story.draw(device)

    def new_page():
        nonlocal page, device
        page += 1
        if writer:
            device = writer.begin_page(PAGE)
            if front and (pid == "@cover" or pid == "@sheet" and not paper):
                return
            if page > 1:
                small((front.plan.get("running_title") or front.plan["title"]) if front else book.title, 25, "running")
            small(str(page), 615, "folio")

    def end_page(continued=False):
        if writer:
            if continued:
                small(f"Continued on page {page + 1}.", 590, "running")
            writer.end_page()

    for pid, blocks in sections(book, order, refs, front, rule_text, paper):
        new_page()
        if pid is not None:
            starts[pid] = page
        y = TOP
        stories = [pdf.Story(b.html, user_css=CSS) for b in blocks]
        # place() previews a block without consuming it; draw() advances its cursor.
        heights = [s.place(pdf.Rect(LEFT, TOP, RIGHT, BOTTOM))[1][3] - TOP for s in stories]
        picture = (art or {}).get(pid)
        if picture:
            path, (width, height) = picture
            # A wider plate than the prose column, with room below for opening lines.
            scale = min((PAGE.width - 36) / width, 338 / height)
            w, h = width * scale, height * scale
            x = (PAGE.width - w) / 2
            pictures.append((page, pdf.Rect(x, y, x + w, y + h), path))
            y += h + 14
        for i, (block, story) in enumerate(zip(blocks, stories)):
            required = heights[i] + block.gap
            if rule_text and i + 1 < len(blocks):
                following = blocks[i+1]
                if (pid == "@rules" and block.html.startswith('<p style="font-size:') or
                        "SKILL" in following.html and "ENDURANCE" in following.html and "<b>" in following.html):
                    required = min(BOTTOM - TOP, required + following.gap + heights[i+1])
            if picture and i+1 < len(blocks) and blocks[i+1].html.endswith("<b>The End</b></p>"):
                required += heights[i+1] + blocks[i+1].gap
            if i + 1 < len(blocks) and blocks[i+1].rule:
                together = required + blocks[i+1].gap + heights[i+1]
                all_choices = required + sum(h + b.gap for h, b in zip(heights[i+1:], blocks[i+1:]))
                if all_choices <= BOTTOM - TOP:
                    required = all_choices
                elif together <= BOTTOM - TOP:
                    required = together
            if y > TOP and y + required > BOTTOM and not (picture and i == 0 and not block.target):
                end_page(True)
                new_page()
                y = TOP
            y += block.gap
            if block.rule:
                rules.append((page, y - 7))
            while True:
                more, rect = story.place(pdf.Rect(LEFT, y, RIGHT, BOTTOM))
                if rect[3] <= y and more:
                    raise ValueError("PDF layout could not fit a line at the selected type size")
                story.draw(device)
                if block.target:
                    links.append((page, rect, block.target))
                y = rect[3]
                if not more:
                    break
                end_page(True)
                new_page()
                y = TOP
        end_page()
    return starts, links, rules, pictures


def export_pdf(book, folder, seed, *, art=None, front=None, quality=None, image_report=False,
               lossless=False, mono=False, pdf_state="standard"):
    from .pdf_images import ImageExport
    images = ImageExport(quality or "digital", lossless)
    order = sorted(set(book.passages) - {book.start})
    random.Random(seed).shuffle(order)
    order.insert(0, book.start)
    rule_text = reader_rules(folder)
    paper = None
    if pdf_state == "explicit":
        from .paper import Paper
        paper = Paper(book, folder)
    refs = {}
    for _ in range(12):
        starts, _, _, _ = layout(book, order, refs, art=art, front=front, rule_text=rule_text, paper=paper)
        if starts == refs:
            break
        refs = starts
    else:
        raise ValueError("PDF page references did not stabilise")
    stream = io.BytesIO()
    writer = pdf.DocumentWriter(stream)
    starts, links, rules, pictures = layout(book, order, refs, writer, art, front, rule_text, paper)
    writer.close()
    if starts != refs:
        raise ValueError("Final PDF layout differs from measured page references")

    edition = "gamebook" + ("-illustrated" if art is not None else "") + ("-front" if front else "")
    if paper:
        edition += "-explicit"
    path = folder / "build" / (edition + ("-" + quality if quality else "") + ".pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with pdf.open(stream=stream.getvalue(), filetype="pdf") as document:
            if front:
                if front.artwork and images.profile != "original":
                    from .front_pages import cover_pdf
                    cover_doc = pdf.open(stream=cover_pdf(front.plan, front.artwork, images), filetype="pdf")
                else:
                    cover_doc = pdf.open(front.cover)
                    if front.artwork:
                        images.record_original(front.artwork, "cover")
                with cover_doc as cover:
                    document[starts["@cover"]-1].show_pdf_page(PAGE, cover, 0)
                if not paper:
                    images.insert(document[starts["@sheet"]-1], PAGE, front.sheet, "sheet")
            for page, rect, image in pictures:
                images.insert(document[page-1], rect, image, "interior", mono=mono, background="white")
            for page, y in rules:
                document[page-1].draw_line((LEFT, y), (RIGHT, y), color=(.48, .32, .21), width=.9)
            for page, rect, target in links:
                document[page-1].insert_link({"kind": pdf.LINK_GOTO, "from": pdf.Rect(rect),
                                              "page": starts[target]-1, "to": pdf.Point(0, 0)})
            document.set_metadata({"title": front.plan["title"] if front else book.title})
            document.subset_fonts()
            document.save(temporary, garbage=4, deflate=True)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    images.report(path, image_report)
    return path, starts
