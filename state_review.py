"""Focused checks and compare-and-set boolean review patches."""
from copy import deepcopy
import json
from typing import Literal

from pydantic import Field

from state_plan import Strict


class Change(Strict):
    kind: Literal["flag", "entry_effect", "choice_effect", "guard", "visited"]
    flag: str = Field(min_length=1)
    previous: bool | None
    value: bool | None
    passage: str
    choice: str | None = None
    alternative: int | None = None
    reason: str = Field(min_length=1)
    evidence: list[str] = Field(min_length=1)


class Review(Strict):
    changes: list[Change] = Field(max_length=24)
    ambiguous: list[str | dict]


def choice_key(rule):
    return rule["passage"], rule["label"], rule["target"]


def findings(spec, book):
    """Find definite local contradictions, not speculative acquisition routes."""
    initial = spec.get("start", {}).get("flags", {})
    entries = spec.get("entries", {})
    rules = {choice_key(rule): rule for rule in spec.get("choices", [])}
    effects = [*entries.values(), *(r.get("effect", {}) for r in rules.values())]
    sources = {k for e in [initial, *(e.get("flags", {}) for e in effects)] for k, v in e.items() if v}
    sources.update(flag for flags in spec.get("optional_pickups", {}).values() for flag in flags)
    for pid, passage in book.passages.items():
        blocked = []
        assigned = entries.get(pid, {}).get("flags", {})
        for n, choice in enumerate(passage.choices, 1):
            rule = rules.get((pid, choice.label, choice.target), {})
            required = [rule, *rule.get("any_of", [])]
            missing = {k for checks in required for k, v in checks.get("flags", {}).items()
                       if v and k not in sources}
            if missing:
                yield f"{pid}:{n}: no true assignment found for {', '.join(sorted(missing))}"
            def conflicts(checks):
                return (any(k in assigned and assigned[k] != v for k,v in checks.get("flags", {}).items())
                        or checks.get("visited", {}).get(pid) is False)

            alternatives = rule.get("any_of", [])
            if conflicts(rule) or (alternatives and all(map(conflicts, alternatives))):
                blocked.append(n)
                yield f"{pid}:{n}: entry state contradicts an outgoing requirement"
        if blocked and len(blocked) == len(passage.choices):
            yield f"{pid}: entry state could block every choice; check the incoming routes"


def apply_review(spec, raw, book, choices):
    review = Review.model_validate_json(raw)
    result = deepcopy(spec)
    rules = {choice_key(r): r for r in result.get("choices", [])}
    evidence_ids = set(book.passages) | choices.keys()
    report = [note if isinstance(note, str) else json.dumps(note, ensure_ascii=False)
              for note in review.ambiguous]
    known = set(result.get("start", {}).get("flags", {}))
    known.update(result.get("equipment", {}))
    known.update(result.get("notes", {}))
    for effect in list(result.get("entries", {}).values()) + [r.get("effect", {}) for r in rules.values()]:
        known.update(effect.get("flags", {}))
    for rule in rules.values():
        for checks in [rule, *rule.get("any_of", [])]:
            known.update(checks.get("flags", {}))
    seen = set()
    for op in review.changes:
        if op.passage not in book.passages or not set(op.evidence) <= evidence_ids:
            raise ValueError("Unknown evidence in state review")
        key = choices.get(op.choice)
        choice_op = op.kind in ("guard", "visited", "choice_effect")
        if (choice_op and (key is None or key[0] != op.passage)) or (not choice_op and op.choice is not None):
            raise ValueError("Unknown or mismatched choice ID in state review")
        if op.kind == "visited" and op.flag not in book.passages:
            raise ValueError("Unknown visited passage in state review")
        if op.kind == "flag" and (op.previous is not None or op.value is not False):
            raise ValueError("New flag declarations must start false")
        if op.kind == "flag":
            initial = result.get("start", {}).get("flags", {})
            if op.flag in known and initial.get(op.flag) is not False:
                raise ValueError("Review cannot redeclare an existing flag")
            known.add(op.flag)
        elif op.kind != "visited" and op.flag not in known:
            raise ValueError(f"Review must declare new flag {op.flag} before use")
        address = op.kind, op.choice if choice_op else op.passage if op.kind == "entry_effect" else None, op.alternative, op.flag
        if address in seen:
            raise ValueError("Conflicting review operations for the same field")
        seen.add(address)
        rule = rules.get(key, {})
        if op.alternative is not None:
            groups = rule.get("any_of", [])
            if op.kind not in ("guard", "visited") or not 0 <= op.alternative < len(groups):
                raise ValueError("Unknown alternative check")
            container = groups[op.alternative]
        elif op.kind == "flag":
            container = result.setdefault("start", {})
        elif op.kind == "entry_effect":
            container = result.get("entries", {}).get(op.passage, {})
        elif op.kind == "choice_effect":
            container = rule.get("effect", {})
        else:
            container = rule
        field = "visited" if op.kind == "visited" else "flags"
        current = container.get(field, {}).get(op.flag)
        if current == op.value:
            continue
        if current != op.previous:
            raise ValueError(f"State review conflict at {op.choice or op.passage}: {op.flag}")
        effect_op = op.kind in ("entry_effect", "choice_effect")
        if effect_op and op.previous is None and container.get("once"):
            report.append(f"{op.passage}: adding to a one-off effect needs manual review: {op.reason}")
            continue
        if op.kind in ("guard", "visited") and op.value is not None and len(book.passages[op.passage].choices) == 1:
            report.append(f"{op.choice}: guard could block the only exit; review manually: {op.reason}")
            continue
        if op.value is None:
            del container[field][op.flag]
            if op.alternative is not None and not (container.get("flags") or container.get("visited")):
                raise ValueError("Removing the last check of an alternative would make it unconditional")
        else:
            container.setdefault(field, {})[op.flag] = op.value
        if op.kind == "entry_effect":
            result.setdefault("entries", {})[op.passage] = container
        if choice_op:
            if key not in rules:
                rule.update(zip(("passage", "label", "target"), key))
                rules[key] = rule
                result.setdefault("choices", []).append(rule)
            if op.kind == "choice_effect":
                rule["effect"] = container
        report.append(f"{op.choice or op.passage}: {op.reason} [{', '.join(op.evidence)}]")
    return result, report
