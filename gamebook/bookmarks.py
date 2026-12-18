"""Local browser snapshots. The API holds its session lock for each operation."""
from datetime import datetime, timezone
from functools import cached_property
from hashlib import sha256
import json
from pathlib import Path
from secrets import randbits
from uuid import uuid4

import config
from . import action_rules
from .cli import adventure_folder
from .compiler import atomic_write


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def page_number(section):
    """Same decorative FNV-1a number as spread.js. Never a lookup key."""
    if section.isascii() and section.isdecimal():
        return section
    value = 2166136261
    for char in section:
        value = ((value ^ ord(char)) * 16777619) & 0xffffffff
    return str(1 + value % 999)


def validate_run(game):
    """Check navigation and frame invariants beyond the terminal's legacy format."""
    path = [*game.history, game.current]
    if path[0] != game.book.start:
        raise ValueError
    if game.pending is not None:
        if game.pending not in game.book.continuations:
            raise ValueError
        path.append(game.pending)
    sheet = game.active
    frames = [*sheet.stack, sheet.state]
    for frame in frames:
        if frame["initial"] != sheet.state["initial"]:
            raise ValueError
        for key, score in sheet.scores.items():
            low = high = score.initial
            if isinstance(low, str):
                n, sides, bonus = score.dice()
                low, high = n + bonus, n * sides + bonus
            initial, current = frame["initial"][key], frame["stats"][key]
            cap = initial if score.maximum == "initial" else score.maximum
            if (not low <= initial <= high or score.minimum is not None and current < score.minimum
                    or cap is not None and current > cap):
                raise ValueError

    def entered(pid, done):
        if sheet.spec["entries"].get(pid, {}).get("once") and pid not in done:
            return [*done, pid]
        return done

    if frames[0]["done"] != entered(path[0], []):
        raise ValueError
    # Check one-off markers without applying effects or choosing between
    # alternative edges to the same passage.
    for pid, target, before, after in zip(path, path[1:], frames, frames[1:]):
        for choice in game.book.passages[pid].choices:
            if choice.target != target:
                continue
            done = before["done"]
            key = [pid, choice.label, target]
            rule = sheet.choices.get(tuple(key), {})
            if rule.get("once") and key in done:
                continue
            if (rule.get("once") or rule.get("effect", {}).get("once")) and key not in done:
                done = [*done, key]
            if after["done"] == entered(target, done):
                break
        else:
            raise ValueError


class ProgressChanged(Exception):
    pass


class Bookmarks:
    def __init__(self, session, root=None):
        folder = session.folder
        self.adventure = adventure_folder(folder.parent.parent, folder.name).name
        if root is None:
            root = folder.parent.parent / config.SAVE_ROOT
        self.directory = Path(root) / self.adventure
        self.auto = self.directory / "autosave.json"
        self.game = session
        self.game.revision = randbits(48)  # fresh token per process, safe in JavaScript
        entry, restored = self.inspect(self.auto)
        self.auto_token = entry["token"]
        self.problem = entry.get("reason")
        if restored:
            self.game = restored

    @cached_property
    def fingerprint(self):
        book = self.game.book
        mechanics = {k: v for k, v in self.game.active.spec.items() if k not in ("source", "item_source")}
        return digest([book.start, sorted(book.continuations), mechanics,
                       [(p.id, p.scene, p.ending, [(c.label, c.target) for c in p.choices])
                        for p in book.passages.values()],
                       action_rules.FOOD_TARGET, action_rules.FOOD_RECOVERY,
                       sorted(action_rules.REDUCIBLE_STATS), sorted(action_rules.ZERO_ENDS_PLAY)])

    @property
    def started(self):
        return self.game.active.initialized

    def path(self, slot):
        if type(slot) is not int or slot not in (1, 2, 3):
            raise ValueError("Invalid bookmark")
        return self.directory / f"slot_{slot:02}.json"

    def write(self, path, game, name=None):
        data = dict(version=1, adventure=self.adventure, fingerprint=self.fingerprint,
                    timestamp=datetime.now(timezone.utc).isoformat(), name=name,
                    token=uuid4().hex, notes=game.notes(), run=game.snapshot())
        data["checksum"] = digest(data)
        text = json.dumps(data, allow_nan=False) + "\n"
        atomic_write(path, text)
        if path == self.auto:
            self.auto_token = sha256(text.encode()).hexdigest()

    def inspect(self, path):
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return dict(status="empty", token="empty"), None
        except OSError:
            return dict(status="unavailable", reason="Cannot read file", token=None), None
        entry = dict(status="unavailable", token=sha256(raw).hexdigest())
        try:
            data = json.loads(raw)
            if (data["version"] != 1 or data["adventure"] != self.adventure
                    or data["fingerprint"] != self.fingerprint):
                return dict(entry, reason="Incompatible adventure or version"), None
            if data.pop("checksum") != digest(data):
                raise ValueError
            name = data["name"]
            if path != self.auto and (not isinstance(name, str) or not name.strip() or len(name) > 48):
                raise ValueError
            if not isinstance(data["notes"], str) or datetime.fromisoformat(data["timestamp"]).tzinfo != timezone.utc:
                raise ValueError
            candidate = self.game.fork(blank=True)
            candidate.saved_notes = data["notes"]
            # The gameplay fingerprint supersedes the generation provenance hash.
            data["run"]["automatic"]["source"] = candidate.active.spec["source"]
            candidate.restore(data["run"])
            validate_run(candidate)
            view = candidate.view()
            stats = {label: s["current"] for label, s in view["character"]["stats"].items()}
            return dict(entry, status="occupied", name=name, timestamp=data["timestamp"],
                        page=page_number(candidate.current), stats=stats), candidate
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError):
            return dict(entry, reason="Damaged save"), None

    def listing(self):
        game = self.game
        return dict(revision=game.revision, continuation=self.started, problem=self.problem,
                    page=page_number(game.current) if self.started else None,
                    slots=[dict(slot=i, **self.inspect(self.path(i))[0]) for i in (1, 2, 3)])

    def commit(self, candidate, *, replace=False):
        # A file damaged or replaced while the server was running must not
        # be silently overwritten by the next move. A confirmed load may replace it.
        if not replace:
            try:
                token = sha256(self.auto.read_bytes()).hexdigest()
            except FileNotFoundError:
                token = "empty"
            if token != self.auto_token:
                raise ProgressChanged("Progress changed on disk. Restart the server or load a bookmark.")
        candidate.revision = self.game.revision + 1
        view = candidate.view()
        self.write(self.auto, candidate)
        self.game, self.problem = candidate, None
        return view

    def restart(self):
        blank = self.game.fork(blank=True)
        blank.revision += 1
        self.auto.unlink(missing_ok=True)
        self.auto_token = "empty"
        self.game, self.problem = blank, None
