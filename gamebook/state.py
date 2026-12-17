"""Optional game state annotations. No prose or dice interpretation."""
from copy import deepcopy
import json


INITIAL_SCORES = {"SKILL": 9, "ENDURANCE": 20, "FORTUNE": 9}


class Sheet:
    def __init__(self, book, path):
        self.spec = json.loads(path.read_text(encoding="utf-8-sig"))
        self.spec.setdefault("entries", {})
        self.spec.setdefault("equipment", {})
        self.spec.setdefault("notes", {})
        self.spec.setdefault("choices", [])
        start = self.spec.setdefault("start", {})
        start.setdefault("flags", {})
        start.setdefault("quantities", {})
        self.choices = {}
        for rule in self.spec["choices"]:
            pid, label, target = (rule[k] for k in ("passage","label","target"))
            key = pid, label, target
            matches = [c for c in book.passages[pid].choices if (c.label,c.target) == (label,target)] if pid in book.passages else []
            if len(matches) != 1 or key in self.choices:
                raise ValueError(f"Missing or ambiguous state mapping: {pid}: {label} -> {target}")
            for required in set(rule.get("visited", {})).union(*(g.get("visited", {}) for g in rule.get("any_of", []))):
                if required not in book.passages:
                    raise ValueError(f"Unknown visited passage in {pid}: {required}")
            self.choices[key] = rule
        for pid in self.spec["entries"]:
            if pid not in book.passages:
                raise ValueError(f"Missing state entry passage: {pid}")
        for pid, flags in self.spec.get("optional_pickups", {}).items():
            if pid not in book.passages or not all(flag in self.spec["equipment"] for flag in flags):
                raise ValueError(f"Invalid optional pickup at {pid}")
        self.start = book.start
        self.reset()

    def reset(self):
        self.state = dict(flags=dict(self.spec["start"]["flags"]), stats=dict(INITIAL_SCORES,
                          **self.spec["start"]["quantities"]), done=[])
        self.stack = []
        self.enter(self.start)

    def apply(self, effect, key):
        if not effect or effect.get("once") and key in self.state["done"]:
            return
        self.state["flags"].update(effect.get("flags",{}))
        for stat, delta in effect.get("add",{}).items():
            self.state["stats"][stat] += delta
            if stat in INITIAL_SCORES:
                self.state["stats"][stat] = min(self.state["stats"][stat], INITIAL_SCORES[stat])
        if effect.get("once"):
            self.state["done"].append(key)

    def enter(self, pid):
        self.apply(self.spec["entries"].get(pid), pid)

    def pickups(self, pid):
        return [(flag, self.spec["equipment"][flag])
                for flag in self.spec.get("optional_pickups", {}).get(pid, [])
                if ["pickup", flag] not in self.state["done"]]

    def take(self, flag):
        self.apply({"flags": {flag: True}, "once": True}, ["pickup", flag])

    def options(self, passage, history):
        visited = set(history) | {passage.id}
        result = []
        for c in passage.choices:
            rule = self.choices.get((passage.id,c.label,c.target),{})
            def matches(check):
                return (all(self.state["flags"].get(k, False) == v for k, v in check.get("flags", {}).items())
                        and all((k in visited) == v for k, v in check.get("visited", {}).items()))

            alternatives = rule.get("any_of", [])
            if matches(rule) and (not alternatives or any(map(matches, alternatives))):
                result.append((c,rule.get("display") or c.label))
        return result

    def select(self, pid, choice):
        self.stack.append(deepcopy(self.state))
        rule = self.choices.get((pid,choice.label,choice.target),{})
        self.apply(rule.get("effect"), [pid,choice.label,choice.target])

    def restore(self, data, depth):
        frames = [data["state"], *data["back"]]
        if not isinstance(data["back"],list) or len(frames) != depth+1:
            raise ValueError
        for frame in frames:
            if (not isinstance(frame["flags"],dict) or not all(type(v) is bool for v in frame["flags"].values())
                    or not isinstance(frame["done"],list) or not isinstance(frame["stats"],dict)
                    or not self.state["stats"].keys() <= frame["stats"].keys()
                    or not all(type(v) is int for v in frame["stats"].values())):
                raise ValueError
        for frame in frames:
            for stat, initial in INITIAL_SCORES.items():
                frame["stats"][stat] = min(initial, frame["stats"][stat])
        self.state, self.stack = data["state"], data["back"]

    def character(self, notes):
        stats = self.state["stats"]
        # Match quantities by resource key, never by similar-looking labels.
        gear = self.spec["equipment"]
        counted = dict(self.spec.get("counted_equipment", {}))
        for k in self.spec["start"]["quantities"]:
            if k in gear:
                counted.setdefault(k, gear[k])
        keys = dict.fromkeys([*INITIAL_SCORES, *self.spec["start"]["quantities"]])
        values = {k: {"current": stats[k]} for k in keys if k not in counted}
        for k, initial in INITIAL_SCORES.items():
            values[k]["initial"] = initial

        flags = self.state["flags"]
        equipment = [label for k, label in gear.items() if flags.get(k) and k not in counted]
        equipment.extend(f"{label}: {stats[k]}" for k, label in counted.items())
        journal = [label for k, label in self.spec["notes"].items() if flags.get(k)]
        return dict(stats=values, equipment=equipment, notes=journal + ([notes] if notes else []))

    def display(self, notes):
        sheet = self.character(notes)
        stats = [f"{k} {v['current']}/{v['initial']}" if "initial" in v else f"{k}: {v['current']}"
                 for k, v in sheet["stats"].items()]
        return ["Stats (current/initial): " + " | ".join(stats),
                "Equipment: " + ("; ".join(sheet["equipment"]) or "none"),
                "Notes: " + ("; ".join(sheet["notes"]) or "none")]
