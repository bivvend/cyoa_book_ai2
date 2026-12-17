import re
from pathlib import PureWindowsPath

from .compiler import compile_book, ending_report, export
from .player import play


def adventure_folder(root, name):
    if not re.fullmatch(r"[\w-]+(?:[ .][\w-]+)*", name) or PureWindowsPath(name).is_reserved():
        raise ValueError("Use a simple adventure directory name")
    return root / "adventures" / name


def offline(root, name, action, debug=False, seed=47, illustrated=False, front_matter=False,
            quality=None, image_report=False, lossless=False, resume=False):
    folder = adventure_folder(root, name)
    if action == "export-sheet":
        from .front_pages import compose
        compose(root, folder, sheet_only=True)
        return
    book, findings = compile_book(folder)
    errors = any(f.severity == "error" for f in findings)
    if action != "play" or debug or errors:
        for finding in findings:
            print(finding)
        passages = book.passages.values()
        choices = [c for p in passages for c in p.choices]
        print(f"{len(book.scenes)} scenes, {len(passages)} passages, {len(choices)} choices, "
              f"{sum(p.ending for p in passages)} endings, "
              f"{sum(c.target not in book.passages for c in choices)} unresolved links (including continuations).")
    if action == "check":
        for line in ending_report(book):
            print(line)
    if errors:
        raise ValueError("Fix manuscript errors before playing or exporting.")
    if action == "play":
        if not (folder / "state.json").exists():
            print("No state.json: playing in manual mode. Use --plan-state to generate annotations.")
        play(book, folder, debug)
    elif action == "serve":
        from .api import serve
        serve(book, folder, resume=resume)
    elif action == "pdf":
        from .print_pdf import export_pdf
        art = None
        mono = False
        if illustrated:
            from illustrations import pdf_art
            art = pdf_art(root, folder, book)
            if art:
                from illustrations import load
                plan = load(folder / "illustrations/plan.json")
                mono = plan.get("pdf_colour", "mono" if plan.get("style") == "pen_ink" else "colour") == "mono"
        front = None
        if front_matter:
            from .front_pages import compose
            front = compose(root, folder)
        path, starts = export_pdf(book, folder, seed, art=art, front=front, quality=quality,
                                  image_report=image_report, lossless=lossless, mono=mono)
        print(f"{path} ({len(starts)} destinations; seed {seed})")
    elif action != "check":
        print(export(book, folder, graph=action == "graph"))
