"""A single player's mutable frame, built from a validated adventure definition."""
from copy import deepcopy

from . import action_rules as config
from .definition import check_slots, equipped_ids, inventory, load_definition, owned
from .opening import Score


class Sheet:
    def __init__(self, book, folder, *, browser=False):
        self.spec = load_definition(book, folder, browser=browser)
        self.scores = {s["id"]: Score.model_validate(s) for s in self.spec["start"]["stats"]}
        self.choices = {(r["passage"], r["label"], r["target"]): r for r in self.spec["choices"]}
        self.start = book.start
        self.stack = []
        self._state = None

    @property
    def initialized(self):
        return self._state is not None

    @property
    def state(self):
        # Loading a save need not roll a throwaway character.
        if self._state is None:
            self.reset()
        return self._state

    @state.setter
    def state(self, frame):
        self._state = frame

    def reset(self):
        start = self.spec["start"]
        rolled = {k: s.roll() for k, s in self.scores.items()}
        self.state = dict(flags=start["flags"].copy(), initial=rolled,
                          stats=rolled | start["quantities"], done=[],
                          equipped=deepcopy(self.spec.get("start_equipped", {})))
        self.stack = []
        self.enter(self.start)

    def apply(self, effect, key):
        if not effect or effect.get("once") and key in self.state["done"]:
            return
        self.state["flags"].update(effect.get("flags", {}))
        for k, delta in effect.get("add", {}).items():
            value = self.state["stats"][k] + delta
            if k in self.scores:
                score = self.scores[k]
                cap = self.state["initial"][k] if score.maximum == "initial" else score.maximum
                if cap is not None:
                    value = min(cap, value)
                if score.minimum is not None:
                    value = max(score.minimum, value)
            else:
                # Voluntary payments are guarded. Involuntary losses cannot create debt.
                value = max(0, value)
            self.state["stats"][k] = value
        for slot, item_id in list(equipped_ids(self.state["equipped"])):
            if not owned(self.spec, self.state, item_id):
                self.unequip(slot, item_id)
        if effect.get("once"):
            self.state["done"].append(key)

    def enter(self, pid):
        self.apply(self.spec["entries"].get(pid), pid)

    def exhausted(self):
        return any(self.state["stats"][k] <= 0 for k in self.scores.keys() & config.ZERO_ENDS_PLAY)

    def unequip(self, slot, key):
        slots = self.state["equipped"]
        if slot == "armour":
            slots[slot].remove(key)
            if slots[slot]:
                return
        del slots[slot]

    def actions(self):
        if self._state is None or self.exhausted() or "item_types" not in self.spec:
            return []
        frame = self.state
        stats = frame["stats"]
        options = []
        for key, score in self.scores.items():
            if key in config.REDUCIBLE_STATS:
                floor = score.minimum if score.minimum is not None else 0
                limit = stats[key] - floor
                if limit > 0:
                    options.append(dict(action="reduce", id=key, label=score.label, max_amount=limit,
                                        food_target=key == config.FOOD_TARGET))
        target = config.FOOD_TARGET
        amount = config.FOOD_RECOVERY
        worn = {key for _, key in equipped_ids(frame["equipped"])}
        for key, kind in self.spec["item_types"].items():
            if not owned(self.spec, frame, key):
                continue
            if kind in ("weapon", "armour"):
                action = "unequip" if key in worn else "equip"
                options.append(dict(action=action, id=key, slot=kind))
            elif kind == "food" and target in self.scores and type(amount) is int and amount > 0:
                gain = min(amount, frame["initial"][target] - stats[target])
                if gain > 0:
                    options.append(dict(action="consume", id=key, target=target, recovery=gain))
        return options

    def act(self, action, key, amount):
        offer = next((a for a in self.actions() if a["action"] == action and a["id"] == key), None)
        if not offer or (action != "reduce" and amount is not None):
            raise ValueError("Unavailable character action or invalid parameters")
        if action == "reduce":
            if type(amount) is not int or not 0 < amount <= offer["max_amount"]:
                raise ValueError(f"Deduct between 1 and {offer['max_amount']}")
            self.apply({"add": {key: -amount}}, None)
        elif action == "consume":
            effect = {"add": {offer["target"]: offer["recovery"]}}
            if key in self.spec["equipment"]:
                effect["flags"] = {key: False}
            else:
                effect["add"][key] = -1
            self.apply(effect, None)
        elif action == "equip":
            slots = self.state["equipped"]
            if offer["slot"] == "armour":
                slots["armour"] = sorted([*slots.get("armour", []), key])
            else:
                slots["weapon"] = key
        else:
            self.unequip(offer["slot"], key)

    def options(self, passage, history):
        if self.exhausted():
            return []
        visited = set(history) | {passage.id}
        frame = self.state

        def matches(check):
            for name, bounds in check.get("quantities", {}).items():
                value = frame["stats"][name]
                if not bounds.get("min", value) <= value <= bounds.get("max", value):
                    return False
            return (all(frame["flags"][k] == v for k, v in check.get("flags", {}).items())
                    and all((k in visited) == v for k, v in check.get("visited", {}).items()))

        result = []
        for c in passage.choices:
            key = passage.id, c.label, c.target
            rule = self.choices.get(key, {})
            if rule.get("once") and list(key) in frame["done"]:
                continue
            alternatives = rule.get("any_of", [])
            if matches(rule) and (not alternatives or any(map(matches, alternatives))):
                result.append((c, rule.get("display") or c.label))
        return result

    def select(self, pid, choice):
        self.stack.append(deepcopy(self.state))
        key = pid, choice.label, choice.target
        rule = self.choices.get(key, {})
        self.apply(rule.get("effect"), list(key))
        if rule.get("once") and list(key) not in self.state["done"]:
            self.state["done"].append(list(key))

    def restore(self, data, depth):
        if data["source"] != self.spec["source"] or not isinstance(data["back"], list) or len(data["back"]) != depth:
            raise ValueError
        start = self.spec["start"]
        for frame in [data["state"], *data["back"]]:
            if (not isinstance(frame["flags"], dict) or frame["flags"].keys() != start["flags"].keys()
                    or not all(type(v) is bool for v in frame["flags"].values())
                    or not isinstance(frame["done"], list) or not isinstance(frame["stats"], dict)
                    or not isinstance(frame["initial"], dict) or frame["initial"].keys() != self.scores.keys()
                    or frame["stats"].keys() != self.scores.keys() | start["quantities"].keys()
                    or not all(type(v) is int for v in [*frame["stats"].values(), *frame["initial"].values()])):
                raise ValueError
            frame.setdefault("equipped", {})
            if not isinstance(frame["equipped"], dict) or any(frame["stats"][k] < 0 for k in start["quantities"]):
                raise ValueError
            check_slots(self.spec, frame)
        self.state, self.stack = data["state"], data["back"]

    def peek_character(self, notes):
        """The rulebook may be opened before the first roll or entry effect."""
        if self._state is not None:
            return self.character(notes)
        start = self.spec["start"]
        stats = {k: s.initial if isinstance(s.initial, int) else None for k, s in self.scores.items()}
        return self._character(notes, dict(flags=start["flags"], initial=stats,
                                           stats=stats | start["quantities"]))

    def character(self, notes):
        return self._character(notes, self.state)

    def _character(self, notes, frame):
        stats = frame["stats"]
        values = {s.label: dict(current=stats[k], initial=frame["initial"][k]) for k, s in self.scores.items()}

        def labels(group):
            return [label for k, label in self.spec[group].items() if frame["flags"][k]]

        equipment = labels("equipment")
        equipment.extend(f"{label}: {stats[k]}" for k, label in self.spec["counted_equipment"].items()
                         if k in self.spec["opening_balances"] or stats[k])
        result = dict(stats=values, equipment=equipment, notes=labels("notes") + ([notes] if notes else []))
        if "item_types" in self.spec:
            result["equipped"] = deepcopy(frame.get("equipped", self.spec["start_equipped"]))
            worn = {key for _, key in equipped_ids(result["equipped"])}
            result["items"] = [
                dict(id=k, label=label, type=self.spec["item_types"][k], quantity=owned(self.spec, frame, k),
                     equipped=k in worn, counted=k in self.spec["counted_equipment"])
                for k, label in inventory(self.spec).items()
                if owned(self.spec, frame, k) or k in self.spec["opening_balances"]]
            result["actions"] = self.actions()
            target = config.FOOD_TARGET
            if target in self.scores and frame["initial"][target] is not None:
                result["food_target"] = dict(label=self.scores[target].label, current=stats[target],
                                             full=stats[target] >= frame["initial"][target])
        return result

    def display(self, notes):
        sheet = self.character(notes)
        stats = [f"{k} {v['current']}/{v['initial']}" for k, v in sheet["stats"].items()]
        return (["Stats (current/initial): " + " | ".join(stats)] if stats else []) + [
            "Equipment: " + ("; ".join(sheet["equipment"]) or "none"),
            "Notes: " + ("; ".join(sheet["notes"]) or "none")]
