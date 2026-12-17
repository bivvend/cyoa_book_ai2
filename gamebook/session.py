"""Shared navigation, state transitions and legacy save format."""
import json
import re

from .compiler import atomic_write
from .state import Sheet


class UnavailableChoice(ValueError):
    pass


class GameSession:
    def __init__(self, book, folder, *, save_pending=True):
        self.book = book
        self.scenes = {scene.id: scene for scene in book.scenes}
        self.save = folder / "saves/progress.json"
        self.sheet = folder / "saves/sheet.md"
        metadata = folder / "state.json"
        self.automatic = Sheet(book, metadata) if metadata.exists() else None
        self.active = self.automatic
        self.current = book.start
        self.history = []
        self.pending = None
        self.revision = 0
        self.save_pending = save_pending

    @property
    def passage(self):
        return self.book.passages[self.current]

    def notes(self):
        return self.sheet.read_text(encoding="utf-8") if self.sheet.exists() else ""

    def options(self):
        if self.pending:
            return []
        passage = self.passage
        available = self.active.options(passage, self.history) if self.active else [(c, c.label) for c in passage.choices]
        ids = {id(c): f"{passage.id}:{n}" for n, c in enumerate(passage.choices, 1)}
        return [(ids[id(c)], c, text) for c, text in available]

    def pickups(self):
        if not self.active or self.pending:
            return []
        positions = {flag: n for n, flag in enumerate(
            self.active.spec.get("optional_pickups", {}).get(self.current, []), 1)}
        return [(f"{self.current}:pickup:{positions[flag]}", flag, f"Take {item}")
                for flag, item in self.active.pickups(self.current)]

    def view(self):
        passage = self.passage
        notes = self.notes()
        entering = not self.history or self.book.passages[self.history[-1]].scene != passage.scene
        prose = (self.scenes[passage.scene].preamble + "\n\n" if entering else "") + passage.body
        return dict(
            revision=self.revision, section=self.current,
            paragraphs=re.split(r"\r?\n[ \t]*\r?\n", prose.strip()) if prose.strip() else [],
            illustration=None,
            choices=[dict(id=cid, text=text) for cid, _, text in self.options()] +
                    [dict(id=cid, text=text) for cid, _, text in self.pickups()],
            character=self.active.character(notes) if self.active else
                      dict(stats={}, equipment=[], notes=[notes] if notes else []),
            ended=passage.ending or self.pending is not None,
            pending=self.pending is not None,
        )

    def choose(self, choice_id):
        for cid, choice, _ in self.options():
            if cid == choice_id:
                if self.active:
                    self.active.select(self.current, choice)
                if choice.target in self.book.continuations:
                    self.pending = choice.target
                    if self.save_pending:
                        self.write_save()
                else:
                    self.history.append(self.current)
                    self.current = choice.target
                    if self.active:
                        self.active.enter(self.current)
                break
        else:
            pickups = {cid: flag for cid, flag, _ in self.pickups()}
            if choice_id not in pickups:
                raise UnavailableChoice("Unknown or unavailable choice")
            self.active.take(pickups[choice_id])
        self.revision += 1
        return self.view()

    def back(self):
        if not (self.pending or self.history):
            return False
        if self.active:
            self.active.state = self.active.stack.pop()
        if self.pending:
            self.pending = None
            self.write_save()
        else:
            self.current = self.history.pop()
        self.revision += 1
        return True

    def restart(self):
        self.active = self.automatic
        if self.active:
            self.active.reset()
        self.current, self.history, self.pending = self.book.start, [], None
        self.revision += 1

    def write_save(self):
        data = dict(current=self.current, history=self.history, pending=self.pending, sheet="sheet.md")
        if self.active:
            data["automatic"] = dict(state=self.active.state, back=self.active.stack)
        atomic_write(self.save, json.dumps(data, indent=2) + "\n")

    def load(self, show=print):
        try:
            data = json.loads(self.save.read_bytes().decode("utf-8"))
            here, past, target = data["current"], data["history"], data["pending"]
            passages = self.book.passages
            if (not isinstance(here, str) or here not in passages or not isinstance(past, list)
                    or not all(isinstance(p, str) and p in passages for p in past)):
                raise ValueError
            if target is not None and (not isinstance(target, str) or
                    target not in [c.target for c in passages[here].choices] or
                    target not in passages and target not in self.book.continuations):
                raise ValueError
            loaded = self.automatic if "automatic" in data else None
            if loaded:
                loaded.restore(data["automatic"], len(past) + int(target is not None))
            elif self.automatic:
                show("Older save: manual mode. Restart to begin a fresh stateful run.")
            self.active = loaded
            self.current, self.history, self.pending = here, past, target
            if self.pending in passages:
                self.history.append(self.current)
                self.current, self.pending = self.pending, None
                if self.active:
                    self.active.enter(self.current)
            self.revision += 1
            return True
        except FileNotFoundError:
            show("No saved progress.")
        except (ValueError, TypeError, KeyError):
            show("Save is malformed or refers to changed passages; position unchanged.")
        return False
