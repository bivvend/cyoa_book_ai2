"""Validated, immutable-in-play mechanics shared by the two readers and print."""
import hashlib
import json
from typing import Literal, get_args

from pydantic import Field, model_validator

from .opening import Strict, Score


class Start(Strict):
    stats: list[Score]
    flags: dict[str, bool]
    quantities: dict[str, int]


class Effect(Strict):
    flags: dict[str, bool] = Field(default_factory=dict)
    add: dict[str, int] = Field(default_factory=dict)
    once: bool = False


class Bounds(Strict):
    min: int | None = None
    max: int | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.min is None and self.max is None:
            raise ValueError("Expected min or max")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("Impossible numeric range")
        return self


class Checks(Strict):
    flags: dict[str, bool] = Field(default_factory=dict)
    visited: dict[str, bool] = Field(default_factory=dict)
    quantities: dict[str, Bounds] = Field(default_factory=dict)


class Choice(Checks):
    passage: str
    label: str
    target: str
    display: str | None = Field(default=None, min_length=1)
    any_of: list[Checks] = Field(default_factory=list)
    effect: Effect = Field(default_factory=Effect)
    once: bool = False


ItemType = Literal["food", "weapon", "armour", "currency", "plot", "none"]
ITEM_TYPES = get_args(ItemType)


def inventory(spec):
    return spec["equipment"] | spec["counted_equipment"]


def owned(spec, frame, key):
    if key in spec["equipment"]:
        return int(frame["flags"][key])
    return frame["stats"][key]


Loadout = dict[str, str | list[str]]


def equipped_ids(loadout):
    if "weapon" in loadout:
        yield "weapon", loadout["weapon"]
    for key in loadout.get("armour", []):
        yield "armour", key


def check_slots(spec, frame):
    slots = frame["equipped"]
    if not isinstance(slots, dict) or slots.keys() - {"weapon", "armour"}:
        raise ValueError("Invalid equipment slots")
    if "armour" in slots:
        pieces = slots["armour"]
        if isinstance(pieces, str):  # A previously saved single piece.
            pieces = [pieces]
        if (not isinstance(pieces, list) or not all(isinstance(k, str) for k in pieces)
                or len(set(pieces)) != len(pieces)):
            raise ValueError("Armour requires distinct item IDs")
        if pieces:
            slots["armour"] = sorted(pieces)
        else:
            del slots["armour"]
    for slot, key in equipped_ids(slots):
        if (not isinstance(key, str) or spec.get("item_types", {}).get(key) != slot
                or owned(spec, frame, key) <= 0):
            raise ValueError(f"Invalid or unowned {slot}: {key}")


class Mechanics(Strict):
    source: str
    opening_balances: list[str]
    start: Start
    equipment: dict[str, str]
    notes: dict[str, str]
    counted_equipment: dict[str, str]
    entries: dict[str, Effect]
    choices: list[Choice]


class Definition(Mechanics):
    item_types: dict[str, ItemType]
    item_source: str
    start_equipped: Loadout


def source_id(book, opening, rules, brief):
    def normalized(text):
        return text.replace("\r\n", "\n").replace("\r", "\n")

    data = [opening, normalized(rules) if rules else None, brief, book.start,
            [(s.id, normalized(s.preamble)) for s in book.scenes],
            [(p.id, normalized(p.body), [(c.label, c.target) for c in p.choices]) for p in book.passages.values()]]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def validate(book, data, *, compiled=False):
    compiled = compiled or bool({"item_types", "item_source", "start_equipped"} & data.keys())
    schema = Definition if compiled else Mechanics
    spec = schema.model_validate(data).model_dump(exclude_defaults=True)
    start = spec["start"]
    flags = set(start["flags"])
    balances = set(start["quantities"])
    scores = {s["id"] for s in start["stats"]}
    numbers = scores | balances
    labels = {}
    for group in (spec["equipment"], spec["notes"], spec["counted_equipment"],
                  {s["id"]: s["label"] for s in start["stats"]}):
        for key, label in group.items():
            if not key or not label or key in labels or label.casefold() in labels.values():
                raise ValueError(f"state.json: duplicate or empty identity/label: {key} ({label})")
            labels[key] = label.casefold()
    if any(n < 0 for n in start["quantities"].values()):
        raise ValueError("state.json: negative opening balance")
    if (not set(spec["opening_balances"]) <= balances or flags & numbers or scores & balances
            or len(scores) != len(start["stats"]) or set(spec["counted_equipment"]) != balances
            or not (spec["equipment"].keys() | spec["notes"].keys()) <= flags):
        raise ValueError("state.json: conflicting or undeclared resource identity")

    if compiled:
        missing = inventory(spec).keys() ^ spec["item_types"].keys()
        if missing:
            raise ValueError(f"Item type coverage mismatch: {sorted(missing)}")
        check_slots(spec, dict(equipped=spec["start_equipped"], flags=start["flags"], stats=start["quantities"]))

    def require(keys, known, where):
        unknown = set(keys) - set(known)
        if unknown:
            raise ValueError(f"{where}: unresolved reference: {', '.join(sorted(unknown))}")

    def check_effect(effect, where):
        require(effect.get("flags", {}), flags, where)
        require(effect.get("add", {}), numbers, where)

    for pid, effect in spec["entries"].items():
        require([pid], book.passages, f"state.json entries.{pid}")
        check_effect(effect, pid)
        if pid == book.start:
            for key, value in effect.get("flags", {}).items():
                if start["flags"][key] and value:
                    raise ValueError(f"{pid}: duplicate starting grant {key} from outline.json")
            for key, delta in effect.get("add", {}).items():
                if delta and (key in scores or key in spec["opening_balances"]):
                    raise ValueError(f"{pid}: conflicting opening quantity {key} from outline.json")

    seen = set()
    for rule in spec["choices"]:
        pid = rule["passage"]
        require([pid], book.passages, "state.json choices")
        matches = [i for i, c in enumerate(book.passages[pid].choices, 1)
                   if (c.label, c.target) == (rule["label"], rule["target"])]
        if len(matches) != 1 or (pid, matches[0]) in seen:
            raise ValueError(f"{pid}: missing, duplicate or ambiguous choice: {rule['label']}")
        seen.add((pid, matches[0]))
        where = f"{pid}:{matches[0]}"
        for checks in [rule, *rule.get("any_of", [])]:
            require(checks.get("visited", {}), book.passages, where)
            require(checks.get("flags", {}), flags, where)
            require(checks.get("quantities", {}), numbers, where)
            if checks is not rule and not checks:
                raise ValueError(f"{where}: empty alternative")
        effect = rule.get("effect", {})
        check_effect(effect, where)
        for key, delta in effect.get("add", {}).items():
            if key in balances and delta < 0:
                if effect.get("once"):
                    rule["once"] = True
                    del effect["once"]
                bounds = rule.setdefault("quantities", {}).setdefault(key, {})
                bounds["min"] = max(-delta, bounds.get("min", 0))
                if bounds.get("max", bounds["min"]) < bounds["min"]:
                    raise ValueError(f"{where}: {key} cost conflicts with maximum")
    return spec


def browser_stamp(book, opening, brief, source):
    """Bind the original definition to all its inputs except the displayable rulebook."""
    return source + " " + source_id(book, opening, None, brief) + "\n"


def cache_browser_stamp(folder, stamp):
    from .compiler import atomic_write
    try:
        atomic_write(folder / "build/browser-source.txt", stamp)
    except OSError as error:
        print(f"Warning: cannot cache browser source check: {error}")


def read_published(raw):
    data = json.loads(raw)
    # Accept an earlier single starting piece without rewriting the adventure.
    slots = data.get("start_equipped") if isinstance(data, dict) else None
    if isinstance(slots, dict) and isinstance(slots.get("armour"), str):
        slots["armour"] = [slots["armour"]]
    return data


def load_definition(book, folder, *, browser=False):
    from .rulebook import reader_rules
    path = folder / "state.json"
    if not path.is_file():
        raise ValueError(f"Missing {path}; generate the adventure before playing or printing explicit state.")
    data = read_published(path.read_bytes())
    if not isinstance(data, dict) or not data.get("source"):
        raise ValueError(f"Incompatible {path}; generate a new adventure from a brief.")
    opening = json.loads((folder / "outline.json").read_text(encoding="utf-8")).get("opening")
    brief = (folder / "brief.md").read_text(encoding="utf-8")
    # A rules edit must not mask a real manuscript change. Never accept a
    # different build's stamp, nor relax source validation for print or CLI.
    use_bookmark = browser and (folder / "combat.json").is_file()
    stamp_path = folder / "build/browser-source.txt"
    stamp = browser_stamp(book, opening, brief, data["source"]) if use_bookmark else None
    try:
        verified = use_bookmark and stamp_path.read_text(encoding="utf-8") == stamp
    except (OSError, UnicodeError):
        verified = False
    if not verified and data["source"] != source_id(book, opening, reader_rules(folder), brief):
        raise ValueError(f"{path} is stale; rerun normal generation.")
    spec = validate(book, data)
    if spec != data:
        raise ValueError(f"{path}: incomplete or noncanonical mechanics; rebuild from source.")
    if use_bookmark and not verified:
        # Existing builds only have a combined hash. Cache a separate check
        # after verifying the complete original, without changing state or saves.
        cache_browser_stamp(folder, stamp)
    return spec
