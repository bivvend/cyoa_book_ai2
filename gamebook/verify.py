"""Non-interactive smoke checks on a real, freshly loaded adventure."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import action_rules
from .compiler import compile_book
from .definition import inventory, validate
from .session import GameSession


def verify_build(folder, expected=None):
    book, findings = compile_book(folder)
    errors = [str(f) for f in findings if f.severity == "error"]
    outline = json.loads((folder / "outline.json").read_bytes())
    missing_scenes = {s["id"] for s in outline["scenes"]} - {s.id for s in book.scenes}
    if missing_scenes:
        errors.append(f"Unwritten scenes: {sorted(missing_scenes)}")
    if errors or book.continuations:
        raise ValueError(f"Structural checks failed: {errors}; continuations: {book.continuations}")
    session = GameSession(book, folder, save_pending=False)
    spec = session.active.spec
    validate(book, spec, compiled=True)
    upstream = json.loads((folder / "build/mechanics.json").read_bytes())
    if any(spec.get(k) != v for k, v in upstream.items()) or inventory(upstream).keys() != spec["item_types"].keys():
        raise ValueError("Compiled inventory or mechanics differ from reviewed inputs")
    print(f"Structural: {len(book.passages)} passages, {sum(len(p.choices) for p in book.passages.values())} "
          f"links, all references and {len(inventory(upstream))} item types checked.")
    for key, label in inventory(upstream).items():
        print(f"  {key}: {label} -> {spec['item_types'][key]}")
    missing = Counter(expected or []) - Counter(spec["item_types"].values())
    if missing:
        raise ValueError(f"Missing expected classifications: {dict(missing)}")
    with TemporaryDirectory() as tmp:
        session.save = Path(tmp) / "progress.json"
        session.sheet = Path(tmp) / "sheet.md"
        view = session.view()
        print("Opening:", session.active.display(""))
        if not view["choices"] and not view["ended"]:
            raise ValueError("Opening has no available transition")
        if view["choices"]:
            cid = view["choices"][0]["id"]
            next_view = session.choose(cid)
            print(f"Observed: {cid} -> {next_view['section']}. Other routes not played.")
            session.back()
        else:
            print("Skipped transition: opening is an ending.")
        exercised = set()
        for action in ("reduce", "consume", "equip", "unequip"):
            options = session.view()["character"]["actions"]
            candidates = [a for a in options if a["action"] == action]
            if action == "reduce":
                candidates = [a for a in candidates if a["id"] not in action_rules.ZERO_ENDS_PLAY
                              or session.active.state["stats"][a["id"]] > 1]
                candidates.sort(key=lambda a: not a.get("food_target"))
            if not candidates:
                print(f"Skipped {action}: no safe opening opportunity.")
                continue
            option = candidates[0]
            key = option["id"]
            before = session.revision
            wanted = deepcopy(session.active.state)
            if action == "reduce":
                wanted["stats"][key] -= 1
            elif action == "consume":
                wanted["stats"][option["target"]] += option["recovery"]
                if key in spec["equipment"]:
                    wanted["flags"][key] = False
                else:
                    wanted["stats"][key] -= 1
            elif option["slot"] == "armour":
                pieces = set(wanted["equipped"].pop("armour", []))
                if action == "equip":
                    pieces.add(key)
                else:
                    pieces.remove(key)
                if pieces:
                    wanted["equipped"]["armour"] = sorted(pieces)
            elif action == "equip":
                wanted["equipped"]["weapon"] = key
            else:
                del wanted["equipped"]["weapon"]
            updated = session.action(action, key, 1 if action == "reduce" else None)
            if session.active.state != wanted or session.history:
                raise ValueError(f"Unexpected changes for {action} {key}")
            if updated["revision"] != before + 1 or updated["section"] != book.start:
                raise ValueError(f"Failed {action}: unexpected revision or movement")
            resumed = GameSession(book, folder, save_pending=False)
            resumed.save, resumed.sheet = session.save, session.sheet
            if not resumed.load() or resumed.view()["character"] != updated["character"]:
                raise ValueError(f"Failed save round trip after {action}")
            exercised.add(action)
            print(f"Observed: {action} {key}; save and reload matched.")
        print(f"Verification passed: {len(exercised)} sheet actions exercised. Output: {folder}")
