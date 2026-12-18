"""Compile only the mechanics of the current parsed manuscript."""
import json
import re

from gamebook.compiler import atomic_write
from gamebook.definition import browser_stamp, cache_browser_stamp, source_id, validate
from gamebook.opening import Opening
from gamebook.rulebook import reader_rules


def assemble(opening, draft, source):
    # The writer cannot replace the opening with a second, inconsistent start.
    start = dict(stats=[s.model_dump() for s in opening.stats],
                 quantities={q.id: q.amount for q in opening.quantities},
                 flags={e.id: True for e in opening.equipment + opening.notes + opening.private})
    if "start" in draft:
        raise ValueError("state.json: second start conflicts with outline.json opening")
    spec = dict(source=source, start=start, opening_balances=list(start["quantities"]),
                entries=draft.pop("entries", {}), choices=draft.pop("choices", []))
    for group, initial in (("equipment", opening.equipment), ("notes", opening.notes),
                           ("counted_equipment", opening.quantities)):
        later = draft.pop(group, {})
        if not isinstance(later, dict):
            raise ValueError(f"state.json: expected id to label mapping in {group}")
        spec[group] = {e.id: e.label for e in initial}
        for key, label in later.items():
            if key in start["flags"] or key in start["quantities"]:
                raise ValueError(f"state.json {group}: duplicate opening or resource grant {key}")
            if group == "counted_equipment":
                start["quantities"][key] = 0
            else:
                start["flags"][key] = False
            spec[group][key] = label
    private = draft.pop("private", [])
    if not isinstance(private, list):
        raise ValueError("state.json private: expected a list of fact IDs")
    for key in private:
        if not isinstance(key, str) or not key or key in start["flags"]:
            raise ValueError(f"state.json private: invalid or duplicate fact {key}")
        start["flags"][key] = False
    if draft:
        raise ValueError(f"Unsupported state annotations: {', '.join(draft)}")
    return spec


def plan_state(root, folder, book, *, review_existing=False, author=None, model=None, rates=None):
    from ai import Author
    from config import OPENAI_MODEL, MODEL_RATES
    from usage import Usage
    from state_review import apply_review, findings

    path = folder / "state.json"
    outline = json.loads((folder / "outline.json").read_text(encoding="utf-8"))
    if "opening" not in outline:
        raise ValueError("outline.json: missing opening; generate a new adventure from a brief.")
    opening = Opening.model_validate(outline["opening"])
    brief = (folder / "brief.md").read_text(encoding="utf-8")
    rules = reader_rules(folder)
    source = source_id(book, outline["opening"], rules, brief)
    original = path.read_bytes() if path.exists() else None
    if original is not None:
        prior = json.loads(original)
        if not isinstance(prior, dict) or not prior.get("source"):
            raise ValueError(f"Incompatible {path}; use a fresh adventure directory.")
        if prior["source"] == source:
            if validate(book, prior) != prior:
                raise ValueError(f"Invalid compiled mechanics in {path}")
            if not review_existing:
                print("Reusing", path)
                return
        elif review_existing:
            raise ValueError("Manuscript changed; rerun normal generation before review.")
    elif review_existing:
        raise ValueError("No compiled state to review.")
    model = model or OPENAI_MODEL
    author = author or Author()
    usage = Usage(folder, model, "state", rates or MODEL_RATES.get(model, {}))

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
    payload.update(opening=outline["opening"], brief=brief, rules=rules)

    def request(stage, data):
        instructions = (root / "prompts" / f"{stage}.md").read_text(encoding="utf-8-sig")
        try:
            reply = author.generate(model, instructions, json.dumps(data, ensure_ascii=False), structured=False,
                                    on_poll=lambda status: usage.record(stage, None, status, poll=True))
        except Exception:
            usage.record(stage, None, "error")
            raise
        usage.record(stage, None, reply.status, reply)
        if reply.status != "completed":
            raise ValueError(f"State not saved: {reply.status} {reply.detail}")
        return reply.text

    if review_existing:
        draft = prior
    else:
        print(f"Compiling adventure state from {len(passages)} passages ({model})", flush=True)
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
            ref = rule.pop("choice", None)
            if not isinstance(ref, str) or ref not in choices or {"passage", "label", "target"} & rule.keys():
                raise ValueError(f"Invalid parsed choice reference: {ref}")
            rule.update(zip(("passage", "label", "target"), choices[ref]))
    citations = draft.pop("evidence", [])
    ambiguous = draft.pop("ambiguous", [])
    if not isinstance(ambiguous, list) or not isinstance(citations, list):
        raise ValueError("State evidence and ambiguous cases must be arrays")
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
        draft = validate(book, assemble(opening, draft, source))
    questions = list(findings(draft, book))
    print("Reviewing boolean state", flush=True)
    raw = request("state_review", dict(payload, proposed_state=draft, evidence=evidence,
                                       findings=questions, ambiguous=ambiguous))
    reviewed, review_notes = apply_review(draft, raw, book, choices)
    reviewed = validate(book, reviewed)
    remaining = list(findings(reviewed, book))
    if (path.read_bytes() if path.exists() else None) != original:
        raise ValueError("State edited during compilation; no changes saved.")
    if not review_existing or reviewed != prior:
        atomic_write(path, json.dumps(reviewed, indent=2, ensure_ascii=False) + "\n")
        print("Saved", path)
        if rules:
            # Separate browser metadata only: a rulebook edit before the first
            # launch must not invalidate the unchanged story or its save ID.
            cache_browser_stamp(folder, browser_stamp(book, outline["opening"], brief, source))
    for note in [*ambiguous, *review_notes, *remaining]:
        print(f"State review: {note}")
    usage.report()
