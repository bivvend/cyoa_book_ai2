"""Offline terminal reader with optional state annotations."""
import json
import re

from .compiler import atomic_write


def play(book, folder, debug=False, ask=input, show=print):
    save = folder / "saves" / "progress.json"
    sheet = folder / "saves" / "sheet.md"
    from .state import Sheet
    metadata = folder / "state.json"
    automatic = Sheet(book, metadata) if metadata.exists() else None
    active = automatic
    current = book.start
    history = []
    pending = None
    scenes = {s.id: s for s in book.scenes}

    def write_save():
        data = dict(current=current, history=history, pending=pending, sheet="sheet.md")
        if active:
            data["automatic"] = dict(state=active.state, back=active.stack)
        atomic_write(save, json.dumps(data, indent=2) + "\n")

    def load_save():
        nonlocal current, history, pending, active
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
            loaded = automatic if "automatic" in data else None
            if loaded:
                loaded.restore(data["automatic"], len(past) + int(target is not None))
            elif automatic:
                show("Older save: manual mode. Restart to begin a fresh stateful run.")
            active = loaded
            current, history, pending = here, past, target
            if pending in book.passages:
                history.append(current)
                current, pending = pending, None
                if active:
                    active.enter(current)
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
                options = [(c,c.label) for c in p.choices]
                if active:
                    notes = sheet.read_text(encoding="utf-8") if sheet.exists() else ""
                    for line in active.display(notes):
                        show(line)
                    options = active.options(p, history)
                    if not options and not p.ending:
                        show("No available choices here. Use the navigation controls below.")
                for i, (c,label) in enumerate(options, 1):
                    show(f"{i}. {label}")
                if active and active.pickups(current):
                    show("T record an optional pickup")
                help_line = ("Number to choose · " if options else "") + (
                    "B back (keeps notes) · N notes · S save · L load · R restart · Q quit")
            show(help_line)
            entering = False
            while True:
                cmd = ask("> ").strip().lower()
                if cmd == "q":
                    return
                if cmd == "b":
                    if active and (pending or history):
                        active.state = active.stack.pop()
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
                    if cmd == "t" and active and active.pickups(current):
                        for flag, item in active.pickups(current):
                            if ask(f"Take {item}? [y/N] ").strip().lower() in ("y", "yes"):
                                active.take(flag)
                        break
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
                            active = automatic
                            if active:
                                active.reset()
                            current, history, entering = book.start, [], True
                        break
                    # Compare strings, so even arbitrarily long invalid input is harmless.
                    choices = {str(i): c for i, c in enumerate((c for c,_ in options), 1)}
                    if cmd in choices:
                        if active:
                            active.select(current,choices[cmd])
                        target = choices[cmd].target
                        if target in book.continuations:
                            pending = target
                            write_save()
                        else:
                            history.append(current)
                            current = target
                            if active:
                                active.enter(current)
                            entering = book.passages[current].scene != p.scene
                        break
                show("Choose one of the displayed options.")
    except (EOFError, KeyboardInterrupt):
        show("Leaving the reader.")
