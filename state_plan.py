"""Compile only the mechanics of the current parsed manuscript."""
import json
import re

from gamebook.compiler import atomic_write
from gamebook.definition import browser_stamp, cache_browser_stamp, read_published, source_id, validate
from gamebook.opening import Opening
from gamebook.rulebook import reader_rules
from item_plan import classify_items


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


def plan_state(root, folder, book, *, review_existing=False, force_items=False, author=None, model=None, rates=None):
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
    upstream = folder / "build/mechanics.json"
    prior = None
    mechanics = None
    if upstream.exists():
        saved = json.loads(upstream.read_bytes())
        if not isinstance(saved, dict) or not saved.get("source"):
            raise ValueError(f"Invalid reviewed mechanics in {upstream}")
        if saved["source"] == source:
            mechanics = validate(book, saved)
    if original is not None and not (force_items and mechanics is not None):
        previous = read_published(original)
        if not isinstance(previous, dict) or not previous.get("source"):
            raise ValueError(f"Incompatible {path}; use a fresh adventure directory.")
        if previous["source"] == source:
            if validate(book, previous) != previous:
                raise ValueError(f"Invalid compiled mechanics in {path}")
            prior = previous
            if mechanics is None:
                # The published definition also contains the reviewed input.
                derived = {"item_types", "item_source", "start_equipped"}
                mechanics = {k: v for k, v in previous.items() if k not in derived}
                atomic_write(upstream, json.dumps(mechanics, indent=2, ensure_ascii=False) + "\n")
    if (review_existing or force_items) and mechanics is None:
        raise ValueError("No matching compiled mechanics; run normal generation first.")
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

    def publish(base):
        result = classify_items(root, folder, book, base, opening, model, request, prior, force_items)
        if (path.read_bytes() if path.exists() else None) != original:
            raise ValueError("State edited during compilation; no changes saved.")
        if result != prior or force_items:
            atomic_write(path, json.dumps(result, indent=2, ensure_ascii=False) + "\n")
            print("Saved", path)
            if rules:
                cache_browser_stamp(folder, browser_stamp(book, outline["opening"], brief, source))
        else:
            print("Reusing", path)

    if mechanics is not None and not review_existing:
        publish(mechanics)
        if usage.rows:
            usage.report()
        return
    if review_existing:
        draft = mechanics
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
    # A failed classification can retry without buying another draft or review.
    atomic_write(upstream, json.dumps(reviewed, indent=2, ensure_ascii=False) + "\n")
    publish(reviewed)
    for note in [*ambiguous, *review_notes, *remaining]:
        print(f"State review: {note}")
    usage.report()
