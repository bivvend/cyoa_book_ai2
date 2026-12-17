"""First-run extraction for the optional terminal Adventure Sheet."""
import json
import os
import re
from pathlib import Path
import tempfile

from pydantic import BaseModel, ConfigDict, Field

from gamebook.state import Sheet


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Start(Strict):
    flags: dict[str, bool] = Field(default_factory=dict)
    quantities: dict[str, int] = Field(default_factory=dict)


class Effect(Strict):
    flags: dict[str, bool] = Field(default_factory=dict)
    add: dict[str, int] = Field(default_factory=dict)
    once: bool = False


class Checks(Strict):
    flags: dict[str, bool] = Field(default_factory=dict)
    visited: dict[str, bool] = Field(default_factory=dict)


class Choice(Checks):
    passage: str
    label: str
    target: str
    display: str | None = Field(default=None, min_length=1)
    any_of: list[Checks] = Field(default_factory=list)
    effect: Effect = Field(default_factory=Effect)


class Plan(Strict):
    start: Start = Field(default_factory=Start)
    equipment: dict[str, str] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)
    counted_equipment: dict[str, str] = Field(default_factory=dict)
    optional_pickups: dict[str, list[str]] = Field(default_factory=dict)
    entries: dict[str, Effect] = Field(default_factory=dict)
    choices: list[Choice] = Field(default_factory=list)


def plan_state(root, folder, book, *, review_existing=False):
    from ai import Author
    from config import OPENAI_MODEL, MODEL_RATES
    from usage import Usage

    path = folder / "state.json"
    if path.exists() and not review_existing:
        print("Reusing", path)
        return
    from state_review import apply_review, findings
    original = path.read_bytes() if path.exists() else None
    if review_existing and original is None:
        raise ValueError("No state.json to review; run --plan-state first.")

    choices = {}
    passages = []
    for p in book.passages.values():
        outgoing = []
        for n, c in enumerate(p.choices, 1):
            cid = f"{p.id}:{n}"
            choices[cid] = p.id, c.label, c.target
            outgoing.append(dict(id=cid, label=c.label, target=c.target))
        passages.append(dict(id=p.id, body=p.body, choices=outgoing))
    payload = dict(start=book.start, preambles={s.id: s.preamble for s in book.scenes}, passages=passages)
    usage = Usage(folder, OPENAI_MODEL, "state", MODEL_RATES.get(OPENAI_MODEL, {}))
    author = Author()

    def request(stage, data):
        instructions = (root / "prompts" / f"{stage}.md").read_text(encoding="utf-8-sig")
        try:
            reply = author.generate(OPENAI_MODEL, instructions, json.dumps(data, ensure_ascii=False),
                                    on_poll=lambda status: usage.record(stage, None, status, poll=True))
        except Exception:
            usage.record(stage, None, "error")
            raise
        usage.record(stage, None, reply.status, reply)
        if reply.status != "completed":
            raise ValueError(f"State not saved: {reply.status} {reply.detail}")
        return reply.text

    if review_existing:
        draft = json.loads(original.decode("utf-8-sig"))
    else:
        print(f"Generating terminal state from {len(passages)} passages ({OPENAI_MODEL})", flush=True)
        try:
            raw = request("state", payload)
        except ValueError as exc:
            if str(exc) != "Model context length exceeded":
                raise
            print("Using the complete choice index with manuscript excerpts.")
            relevant = re.compile(r"record|take|lose|give|receive|dies|dead|learn|spend|if |unless", re.I)
            excerpts = {}
            for passage in passages:
                prose = passage["body"]
                matches = re.split(r"\r?\n[ \t]*\r?\n", prose)
                excerpts[passage["id"]] = (prose if passage["id"] == book.start else
                    "\n\n".join(para for para in matches if relevant.search(para))[:950] or prose[:250])
            payload = dict(payload, passages=[dict(id=p["id"], choices=p["choices"]) for p in passages],
                           excerpts=excerpts)
            raw = request("state", payload)
        draft = json.loads(raw)
        if not isinstance(draft, dict) or not isinstance(draft.get("choices", []), list):
            raise ValueError("Expected a state object with a list of choice annotations")
        for rule in draft.get("choices", []):
            if not isinstance(rule, dict):
                raise ValueError("Expected a choice annotation object")
            if "choice" in rule:
                ref = rule.pop("choice")
                if ref not in choices or {"passage", "label", "target"} & rule.keys():
                    raise ValueError(f"Invalid parsed choice reference: {ref}")
                rule.update(zip(("passage", "label", "target"), choices[ref]))
    citations = draft.pop("evidence", [])
    ambiguous = draft.pop("ambiguous", [])
    evidence_ids = set(book.passages) | choices.keys()
    evidence = []
    for citation in citations:
        ids = citation.get("ids") if isinstance(citation, dict) else None
        if not isinstance(ids, list) or not ids or not all(isinstance(ref, str) for ref in ids):
            ambiguous.append(f"Malformed supporting citation omitted: {citation!r}")
            continue
        unknown = [ref for ref in ids if ref not in evidence_ids]
        if unknown:
            ambiguous.append(f"Unknown supporting IDs omitted: {', '.join(unknown)}. "
                             f"Check this claim: {citation.get('reason', '')}")
        verified = [ref for ref in ids if ref in evidence_ids]
        if verified:
            evidence.append({**citation, "ids": verified})
    if not review_existing:
        manual = [rule for rule in draft.get("choices", []) if "quantities" in rule]
        for rule in manual:
            ambiguous.append(f"{rule.get('passage')}: left choice manual because numeric requirements "
                             f"are unsupported: {rule.get('label')}")
        draft["choices"] = [rule for rule in draft.get("choices", []) if "quantities" not in rule]
    plan = Plan.model_validate(draft)
    scores = {"SKILL","ENDURANCE","FORTUNE"}
    quantities = set(plan.start.quantities)
    if quantities & scores or not plan.counted_equipment.keys() <= quantities:
        raise ValueError("Invalid starting quantities or counted equipment")
    for effect in [*plan.entries.values(), *(c.effect for c in plan.choices)]:
        if not effect.add.keys() <= quantities | scores:
            raise ValueError("Effect changes an undeclared quantity")
    if not review_existing:
        draft = plan.model_dump(exclude_defaults=True, exclude_none=True)
        draft["choices"] = [
            rule for rule in draft.get("choices", [])
            if rule.get("flags") or rule.get("visited") or rule.get("any_of") or rule.get("effect")
            or rule.get("display", rule["label"]) != rule["label"]
        ]
        for rule in draft["choices"]:
            if rule.get("display") == rule["label"]:
                del rule["display"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        candidate = Path(tmp) / "state.json"
        candidate.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
        Sheet(book, candidate)
        questions = list(findings(draft, book))
        print("Reviewing boolean state", flush=True)
        raw = request("state_review", dict(payload, proposed_state=draft, evidence=evidence,
                                          findings=questions, ambiguous=ambiguous))
        reviewed, review_notes = apply_review(draft, raw, book, choices)
        Plan.model_validate(reviewed)
        candidate.write_text(json.dumps(reviewed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        Sheet(book, candidate)
        remaining = list(findings(reviewed, book))
        if original is not None:
            if path.read_bytes() != original:
                raise ValueError("State was edited during review; no patch saved.")
            if reviewed != draft:
                os.replace(candidate, path)
        else:
            try:
                os.link(candidate, path)
            except FileExistsError:
                print("Reusing concurrently created", path)
                return
    print("Unchanged" if review_existing and reviewed == draft else "Saved", path)
    for note in [*ambiguous, *review_notes, *remaining]:
        print(f"State review: {note}")
