"""One bounded classification batch over the complete reviewed inventory."""
import hashlib
import json

from pydantic import Field

from gamebook.definition import ITEM_TYPES, Loadout, inventory, validate
from gamebook.opening import Strict


class Setup(Strict):
    types: dict[str, str] = Field(default_factory=dict)
    equipped: Loadout = Field(default_factory=dict)


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate ID: {key}")
        result[key] = value
    return result


def evidence(book, mechanics, situation):
    items = {k: dict(label=v, context=[]) for k, v in inventory(mechanics).items()}

    def add(keys, text):
        for key in keys:
            if key in items and len(items[key]["context"]) < 2:
                items[key]["context"].append(text[:420])

    start = mechanics["start"]
    add(mechanics["opening_balances"] + [k for k, v in start["flags"].items() if v], situation)
    for pid, effect in mechanics["entries"].items():
        add(effect.get("flags", {}).keys() | effect.get("add", {}).keys(), book.passages[pid].body)
    for choice in mechanics["choices"]:
        keys = set()
        for rule in (choice, choice.get("effect", {}), *choice.get("any_of", [])):
            for group in ("flags", "add", "quantities"):
                keys.update(rule.get(group, {}))
        target = book.passages.get(choice["target"])
        add(keys, choice["label"] + (" " + target.body if target else ""))
    return items


def classify_items(root, folder, book, mechanics, opening, model, request, previous=None, force=False):
    items = evidence(book, mechanics, opening.situation)
    path = folder / "items.json"
    setup = Setup()
    if path.exists():
        setup = Setup.model_validate(json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique))
    overrides = setup.types
    invalid = [k for k, v in overrides.items() if k not in items or v not in ITEM_TYPES]
    if invalid:
        raise ValueError(f"items.json: unknown item or invalid override: {invalid}; allowed: {ITEM_TYPES}")
    instructions = (root / "prompts/items.md").read_text(encoding="utf-8-sig") if items else ""
    fingerprint = hashlib.sha256(json.dumps(
        [items, setup.model_dump(), instructions, model, ITEM_TYPES], sort_keys=True).encode()).hexdigest()
    types = overrides.copy()
    cached = not force and previous and previous.get("item_source") == fingerprint
    if cached:
        types = previous["item_types"] | overrides

    def report():
        print(f"Items: {len(items)} discovered, {len(overrides)} author overrides, "
              f"{len(types)-len(overrides)} model classifications{' (cached)' if cached else ''}, "
              f"{list(types.values()).count('none')} explicit none, {len(items)-len(types)} unresolved.")

    for _ in range(2):
        pending = {k: v for k, v in items.items() if k not in types}
        if not pending:
            break
        print(f"Classifying {len(pending)} inventory IDs ({model})", flush=True)
        try:
            raw = request("items", pending)
        except (ValueError, RuntimeError, OSError) as error:
            report()
            raise ValueError(f"Item request failed for {list(pending)}: {error}") from error
        try:
            reply = json.loads(raw, object_pairs_hook=unique)
            if not isinstance(reply, dict):
                raise ValueError("expected an ID-to-type JSON object")
            unknown = reply.keys() - pending.keys()
            if unknown:
                raise ValueError(f"unexpected IDs: {sorted(unknown)}")
        except (TypeError, ValueError) as error:
            print(f"Rejected item response: {error}")
            reply = {}
        for key in pending:
            if key not in reply:
                print(f"Missing item type: {key}")
            elif reply[key] not in ITEM_TYPES:
                print(f"Invalid item type for {key}: {reply[key]!r}")
            else:
                types[key] = reply[key]
    report()
    if items.keys() != types.keys():
        raise ValueError(f"Unresolved item IDs: {sorted(items.keys() - types.keys())}; "
                         "check items.json or retry --classify-items")
    return validate(book, dict(mechanics, item_types=types, item_source=fingerprint,
                               start_equipped=setup.equipped), compiled=True)
