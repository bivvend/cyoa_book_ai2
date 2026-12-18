"""Shared navigation, state transitions and session saves."""
from copy import copy, deepcopy
import json
import re

from .compiler import atomic_write
from .state import Sheet


class UnavailableChoice(ValueError):
    pass


class GameSession:
    def __init__(self, book, folder, *, save_pending=True, browser=False):
        self.book = book
        self.scenes = {scene.id: scene for scene in book.scenes}
        self.folder = folder
        self.saved_notes = None
        self.save = folder / "saves/progress.json"
        self.sheet = folder / "saves/sheet.md"
        self.active = Sheet(book, folder, browser=browser)
        self.current = book.start
        self.history = []
        self.pending = None
        self.revision = 0
        self.save_pending = save_pending

    @property
    def passage(self):
        return self.book.passages[self.current]

    def notes(self):
        if self.saved_notes is not None:
            return self.saved_notes
        return self.sheet.read_text(encoding="utf-8") if self.sheet.exists() else ""

    def options(self):
        if self.pending:
            return []
        passage = self.passage
        available = self.active.options(passage, self.history)
        ids = {id(c): f"{passage.id}:{n}" for n, c in enumerate(passage.choices, 1)}
        return [(ids[id(c)], c, text) for c, text in available]

    def view(self):
        passage = self.passage
        notes = self.notes()
        entering = not self.history or self.book.passages[self.history[-1]].scene != passage.scene
        prose = (self.scenes[passage.scene].preamble + "\n\n" if entering else "") + passage.body
        return dict(
            revision=self.revision, section=self.current,
            paragraphs=re.split(r"\r?\n[ \t]*\r?\n", prose.strip()) if prose.strip() else [],
            illustration=None,
            choices=[dict(id=cid, text=text) for cid, _, text in self.options()],
            character=self.active.character(notes),
            ended=passage.ending or self.pending is not None or self.active.exhausted(),
            pending=self.pending is not None,
        )

    def action(self, action, key, amount=None, *, persist=True):
        # The API commits a detached candidate; terminal actions save here.
        if not self.active.initialized:
            raise ValueError("Read the game before acting")
        before = self.active.state
        self.active.state = deepcopy(before)
        try:
            self.active.act(action, key, amount)
            view = self.view()
            if persist:
                self.write_save()
        except Exception:
            self.active.state = before
            raise
        self.revision += 1
        view["revision"] = self.revision
        return view

    def choose(self, choice_id):
        for cid, choice, _ in self.options():
            if cid == choice_id:
                self.active.select(self.current, choice)
                if choice.target in self.book.continuations:
                    self.pending = choice.target
                    if self.save_pending:
                        self.write_save()
                else:
                    self.history.append(self.current)
                    self.current = choice.target
                    self.active.enter(self.current)
                break
        else:
            raise UnavailableChoice("Unknown or unavailable choice")
        self.revision += 1
        return self.view()

    def back(self):
        if not (self.pending or self.history):
            return False
        self.active.state = self.active.stack.pop()
        if self.pending:
            self.pending = None
            self.write_save()
        else:
            self.current = self.history.pop()
        self.revision += 1
        return True

    def restart(self):
        self.active.reset()
        self.current, self.history, self.pending = self.book.start, [], None
        self.revision += 1

    def fork(self, *, blank=False):
        """Share the immutable book and rules, never the mutable current frame."""
        other = copy(self)
        other.active = copy(self.active)
        other.save_pending = False
        if blank:
            other.current, other.pending, other.saved_notes = self.book.start, None, None
            other.history, other.active.stack, other.active.state = [], [], None
        else:
            other.history = self.history.copy()
            other.active.stack = self.active.stack.copy()
            other.active.state = deepcopy(self.active.state)
        return other

    def snapshot(self):
        data = dict(current=self.current, history=self.history, pending=self.pending, sheet="sheet.md")
        data["automatic"] = dict(source=self.active.spec["source"], state=self.active.state, back=self.active.stack)
        return data

    def write_save(self):
        atomic_write(self.save, json.dumps(self.snapshot(), indent=2) + "\n")

    def restore(self, data):
        here, past, target = data["current"], data["history"], data["pending"]
        passages = self.book.passages
        if (not isinstance(here, str) or here not in passages or not isinstance(past, list)
                or not all(isinstance(p, str) and p in passages for p in past)):
            raise ValueError
        if target is not None and (not isinstance(target, str) or
                target not in [c.target for c in passages[here].choices] or
                target not in passages and target not in self.book.continuations):
            raise ValueError
        self.active.restore(data["automatic"], len(past) + int(target is not None))
        self.current, self.history, self.pending = here, past, target

    def load(self, show=print):
        try:
            data = json.loads(self.save.read_bytes().decode("utf-8"))
            self.restore(data)
            self.revision += 1
            return True
        except FileNotFoundError:
            show("No saved progress.")
        except (ValueError, TypeError, KeyError):
            show("Save is incompatible, malformed or refers to changed passages; position unchanged.")
        return False
