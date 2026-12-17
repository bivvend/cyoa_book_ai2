"""Terminal interaction for the shared game session."""
import re

from .compiler import atomic_write
from .session import GameSession


def play(book, folder, debug=False, ask=input, show=print):
    session = GameSession(book, folder)
    scenes = {s.id: s for s in book.scenes}

    def edit_notes():
        old = session.notes()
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
        atomic_write(session.sheet, prefix + "".join(line + "\n" for line in lines))
        show("Adventure Sheet saved.")

    try:
        if session.save.exists() and ask("Resume saved progress? [y/N] ").strip().lower() in ("y", "yes"):
            session.load(show)
        entering = True
        while True:
            p = session.passage
            active = session.active
            if session.pending:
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
                options = session.options()
                if active:
                    for line in active.display(session.notes()):
                        show(line)
                    if not options and not p.ending:
                        show("No available choices here. Use the navigation controls below.")
                for i, (_, _, label) in enumerate(options, 1):
                    show(f"{i}. {label}")
                if session.pickups():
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
                    if not session.back():
                        show("Already at the beginning.")
                        continue
                    entering = session.passage.scene != p.scene
                    break
                if not session.pending:
                    if cmd == "t" and session.pickups():
                        for action_id, _, label in session.pickups():
                            if ask(f"{label}? [y/N] ").strip().lower() in ("y", "yes"):
                                session.choose(action_id)
                        break
                    if cmd == "n":
                        edit_notes()
                        break
                    if cmd == "s":
                        session.write_save()
                        show("Progress saved.")
                        continue
                    if cmd == "l":
                        entering = session.load(show)
                        break
                    if cmd == "r":
                        if ask("Restart here? Existing save and notes stay unchanged. [y/N] ").strip().lower() in ("y", "yes"):
                            session.restart()
                            entering = True
                        break
                    choices = {str(i): cid for i, (cid, _, _) in enumerate(options, 1)}
                    if cmd in choices:
                        session.choose(choices[cmd])
                        entering = session.passage.scene != p.scene
                        break
                show("Choose one of the displayed options.")
    except (EOFError, KeyboardInterrupt):
        show("Leaving the reader.")
