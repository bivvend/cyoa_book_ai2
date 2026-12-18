"""Render the compiled checks and effects as pencil-and-paper operations."""
from .definition import load_definition


class Paper:
    def __init__(self, book, folder):
        spec = self.spec = load_definition(book, folder)
        self.rules = {(r["passage"], r["label"], r["target"]): r for r in spec["choices"]}
        self.names = {s["id"]: s["label"] for s in spec["start"]["stats"]} | spec["counted_equipment"]
        self.marks = {}
        # A neutral mark can be tested without revealing the fact it stands for.
        for rule in spec["choices"]:
            for checks in [rule, *rule.get("any_of", [])]:
                for pid in checks.get("visited", {}):
                    self.mark("visit", pid)
                for key in checks.get("flags", {}):
                    if key not in spec["equipment"]:
                        self.mark("fact", key)

    def mark(self, kind, key):
        return self.marks.setdefault((kind, key), f"Seal {len(self.marks) + 1}")

    def setup(self):
        start = self.spec["start"]
        yield "Prepare your sheet once, before beginning. Keep each balance separate. Unlisted balances start at zero. Tick and erase numbered seals in pencil as instructed."
        for s in start["stats"]:
            value = s["initial"]
            rule = f"roll {value} once" if isinstance(value, str) else f"start at {value}"
            if s["minimum"] is not None:
                rule += f"; minimum {s['minimum']}"
            if s["maximum"] is not None:
                cap = "initial score" if s["maximum"] == "initial" else s["maximum"]
                rule += f"; maximum {cap}"
            yield f"{s['label']}: {rule}. Initial ______    Current ______"
        for key, item in self.spec["equipment"].items():
            if start["flags"][key]:
                yield f"Carry: {item}"
        for key in self.spec["opening_balances"]:
            yield f"{self.names[key]}: {start['quantities'][key]}"
        for key, active in start["flags"].items():
            if active:
                if key in self.spec["notes"]:
                    yield "Note: " + self.spec["notes"][key]
                if ("fact", key) in self.marks:
                    yield "Tick " + self.mark("fact", key) + "."

    def checks(self, group):
        parts = []
        for key, present in group.get("flags", {}).items():
            if key in self.spec["equipment"]:
                parts.append(("you have " if present else "you lack ") + self.spec["equipment"][key])
            else:
                parts.append(self.mark("fact", key) + (" is ticked" if present else " is blank"))
        for pid, visited in group.get("visited", {}).items():
            parts.append(self.mark("visit", pid) + (" is ticked" if visited else " is blank"))
        for key, bounds in group.get("quantities", {}).items():
            for limit, term in (("min", "at least"), ("max", "at most")):
                if limit in bounds:
                    parts.append(f"you have {term} {bounds[limit]} {self.names[key]}")
        return parts

    def effect(self, effect, address):
        actions = []
        for key, value in effect.get("flags", {}).items():
            if key in self.spec["equipment"]:
                actions.append(("Take " if value else "Cross off ") + self.spec["equipment"][key])
            if key in self.spec["notes"]:
                actions.append(("Note: " if value else "Cross off the note: ") + self.spec["notes"][key])
            if ("fact", key) in self.marks:
                actions.append(("Tick " if value else "Erase ") + self.mark("fact", key))
        for key, delta in effect.get("add", {}).items():
            if delta:
                if delta > 0:
                    actions.append(f"Add {delta} to {self.names[key]}")
                else:
                    loss = f"Deduct {-delta} from {self.names[key]}"
                    if isinstance(address, str) and key in self.spec["counted_equipment"]:
                        loss += " (not below zero)"
                    actions.append(loss)
        if not actions:
            return ""
        if effect.get("once"):
            mark = self.mark("effect", address)
            return f"Only if {mark} is blank: tick {mark}; " + "; ".join(a.rstrip(".") for a in actions) + "."
        return " ".join(a.rstrip(".") + "." for a in actions)

    def entry(self, pid):
        if ("visit", pid) in self.marks:
            yield "Tick " + self.mark("visit", pid) + "."
        instruction = self.effect(self.spec["entries"].get(pid, {}), pid)
        if instruction:
            yield instruction

    def choice(self, pid, choice):
        address = pid, choice.label, choice.target
        rule = self.rules.get(address, {})
        conditions = self.checks(rule)
        groups = [" and ".join(self.checks(g)) for g in rule.get("any_of", [])]
        if groups:
            conditions.append("(" + " or ".join(groups) + ")")
        instructions = []
        if rule.get("once"):
            mark = self.mark("choice", address)
            conditions.append(mark + " is blank")
            instructions.append(f"Tick {mark}.")
        prefix = "Only if " + " and ".join(conditions) + ": " if conditions else ""
        label = prefix + (rule.get("display") or choice.label)
        actions = self.effect(rule.get("effect", {}), address)
        if actions:
            instructions.append(actions)
        if instructions:
            label += " Before turning: " + " ".join(instructions)
        return label
