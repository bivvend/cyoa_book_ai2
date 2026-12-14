"""Terminal reader. Conditions and the Adventure Sheet belong to the reader."""
import json
import re

from .compiler import atomic_write


def play(book, folder, debug=False, ask=input, show=print):
    save = folder / "saves" / "progress.json"
    sheet = folder / "saves" / "sheet.md"
    current = book.start
    history = []
    pending = None
    scenes = {s.id: s for s in book.scenes}

    def write_save():
        data = dict(current=current, history=history, pending=pending, sheet="sheet.md")
        atomic_write(save, json.dumps(data, indent=2) + "\n")

    def load_save():
        nonlocal current, history, pending
        try:
            data = json.loads(save.read_bytes().decode("utf-8"))
            here, past, target = data["current"], data["history"], data["pending"]
            if (not isinstance(here, str) or here not in book.passages or not isinstance(past, list)
                    or not all(isinstance(p, str) and p in book.passages for p in past)):
                raise ValueError
            if target is not None and (not isinstance(target, str) or
                    target not in [c.target for c in book.passages[here].choices] or
                    target not in book.passages and target not in book.continuations):
                raise ValueError
            current, history, pending = here, past, target
            if pending in book.passages:
                history.append(current)
                current, pending = pending, None
            return True
        except FileNotFoundError:
            show("No saved progress.")
        except (ValueError, TypeError, KeyError):
            show("Save is malformed or refers to changed passages; position unchanged.")
        return False

    def edit_notes():
        old = sheet.read_bytes().decode("utf-8") if sheet.exists() else ""
        show(old or "(Adventure Sheet is empty.)")
        action = ask("Append, replace, or keep sheet? [A/R/Enter] ").strip().lower()
        if action not in ("a", "r"):
            return
        show("Enter Markdown lines; a line containing only . finishes.")
        lines = []
        while (line := ask("")) != ".":
            lines.append(line)
        prefix = old if action == "a" else ""
        if prefix and not prefix.endswith(("\r", "\n")) and lines:
            prefix += "\n"
        atomic_write(sheet, prefix + "".join(line + "\n" for line in lines))
        show("Adventure Sheet saved.")

    try:
        if save.exists() and ask("Resume saved progress? [y/N] ").strip().lower() in ("y", "yes"):
            load_save()
        entering = True
        while True:
            p = book.passages[current]
            if pending:
                show("The current manuscript ends here. Your place is saved for the next scene.")
                help_line = "B back (keeps notes) · Q quit"
            else:
                if entering and scenes[p.scene].preamble.strip():
                    for fragment in scenes[p.scene].fragments:
                        if fragment["kind"] == "heading":
                            break
                        if fragment["kind"] == "title":
                            title = re.sub(r"^" + re.escape(p.scene) + r"[ \t]+[??-][ \t]+",
                                           "", scenes[p.scene].title)
                            show(title)
                        else:
                            show(fragment["raw"].removeprefix("\ufeff").rstrip("\r\n"))
                if debug:
                    show(f"[{p.id} {p.file}:{p.line}]")
                show(p.body)
                for i, c in enumerate(p.choices, 1):
                    show(f"{i}. {c.label}")
                help_line = ("Number to choose · " if p.choices else "") + (
                    "B back (keeps notes) · N notes · S save · L load · R restart · Q quit")
            show(help_line)
            entering = False
            while True:
                cmd = ask("> ").strip().lower()
                if cmd == "q":
                    return
                if cmd == "b":
                    if pending:
                        pending = None
                        write_save()
                    elif history:
                        current = history.pop()
                        entering = book.passages[current].scene != p.scene
                    else:
                        show("Already at the beginning.")
                        continue
                    break
                if not pending:
                    if cmd == "n":
                        edit_notes()
                        break
                    if cmd == "s":
                        write_save()
                        show("Progress saved.")
                        continue
                    if cmd == "l":
                        entering = load_save()
                        break
                    if cmd == "r":
                        if ask("Restart here? Existing save and notes stay unchanged. [y/N] ").strip().lower() in ("y", "yes"):
                            current, history, entering = book.start, [], True
                        break
                    # Compare strings, so even arbitrarily long invalid input is harmless.
                    choices = {str(i): c for i, c in enumerate(p.choices, 1)}
                    if cmd in choices:
                        target = choices[cmd].target
                        if target in book.continuations:
                            pending = target
                            write_save()
                        else:
                            history.append(current)
                            current = target
                            entering = book.passages[current].scene != p.scene
                        break
                show("Choose one of the displayed options.")
    except (EOFError, KeyboardInterrupt):
        show("Leaving the reader.")
