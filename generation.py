import json
import os
from pathlib import Path, PureWindowsPath
import re
import tempfile


from gamebook.opening import Opening
from gamebook.cover import generate_emblem, plan_cover
from memory import SceneMemory
from usage import Usage
from gamebook.rulebook import reader_rules, target_fights


def read(path):
    # Preserve line endings as well as the contents of manually edited prose.
    value = path.read_bytes().decode("utf-8")
    if not value.strip():
        raise ValueError(f"Empty file: {path}. Restore or move it aside to continue.")
    return value


def save(path, value, *, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        temporary.write_bytes(value.encode("utf-8"))
        # Publish a complete file without replacing a competing writer's result.
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def parse_outline(value):
    data = json.loads(value)
    if not isinstance(data, dict) or set(data) != {"opening", "scenes"}:
        raise ValueError("outline.json requires an opening and scenes; build a new adventure from a brief")
    Opening.model_validate(data["opening"])
    scenes = data["scenes"]
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("Outline needs at least one scene")
    seen = set()
    for number, scene in enumerate(scenes, 1):
        if (not isinstance(scene, dict) or set(scene) != {"id", "title", "description"}
                or not all(isinstance(v, str) and v.strip() for v in scene.values())
                or not re.fullmatch(r"S[0-9]+", scene["id"]) or scene["id"] in seen):
            raise ValueError(f"Invalid or duplicate scene ID at outline entry {number}")
        seen.add(scene["id"])
    return scenes


def blocks(inputs):
    return "\n\n".join(f"<{label}>\n{body}\n</{label}>" for label, body in inputs)


def writer_input(folder, scene_id, mode):
    """Read only the history preceding the target, in itinerary order."""
    outline = read(folder / "outline.json")
    scenes = parse_outline(outline)
    index = next(i for i, scene in enumerate(scenes) if scene["id"] == scene_id)
    inputs = [("brief", read(folder / "brief.md")), ("plot", read(folder / "plot.md")),
              ("outline", outline), ("current_scene", json.dumps(scenes[index], ensure_ascii=False))]
    if index + 1 < len(scenes):
        handover = "Intermediate scene: keep at least one viable route onwards to " + scenes[index + 1]["id"] + "_start."
    else:
        handover = "Final scene: resolve the central objective and show the consequences of the reader's actions. Resolve every remaining route with a genuine ending. Do not link to another scene."
    inputs.extend([("adventure_name", folder.name), ("handover", handover)])
    for i, scene in enumerate(scenes[:index]):
        sid = scene["id"]
        prose = "scenes" if mode == "full" or i == index - 1 else "scene_notes"
        inputs.append((f"{prose}_{sid}", read(folder / prose / f"{sid}.md")))
        memory = SceneMemory.model_validate_json(read(folder / "memory" / f"{sid}.json"))
        lines = [f"[{e.source_passage}] {e.name} ({e.category}) — {e.description}" for e in memory.entries]
        inputs.append((f"memory_{sid}", "\n".join(lines)))
    return blocks(inputs)


def selected(ids, until):
    if until == "outline":
        return []
    if until == "all":
        return ids
    if until is None:
        return ids[:3]
    if until not in ids:
        last = ids[-1] if ids else "none"
        raise ValueError(f"{until} is outside the outline (last scene: {last})")
    return ids[:ids.index(until) + 1]


def run(root, adventure, until, model, author, *, context_mode="compact", memory_only=False,
        refresh_memory=None, rates=None, review_enabled=False, explicit_review=False,
        bypass_review=False, reviewer=None, reviewer_rates=None, artwork=True):
    if (not re.fullmatch(r"[\w-]+(?:[ .][\w-]+)*", adventure)
            or PureWindowsPath(adventure).is_reserved()):
        raise ValueError("Use a simple adventure directory name")
    if until not in (None, "all", "plot", "outline") and not re.fullmatch(r"S[0-9]+", until):
        raise ValueError("Use --until plot, outline, all, or an outlined scene ID such as S04")
    folder = root / "adventures" / adventure
    usage = Usage(folder, model, context_mode, rates or {})

    review_usage = Usage(folder, reviewer or model, context_mode,
                         (rates if not reviewer or reviewer == model else reviewer_rates) or {})

    def request(kind, prompt, sid=None):
        ledger = review_usage if kind == "review_plot" else usage
        instructions = read(root / "prompts" / f"{kind}.md")
        rules = reader_rules(folder)
        if rules and kind in ("plot", "outline", "scene"):
            guidance = read(root / "prompts/combat_author.md")
            instructions += "\n\n" + guidance.replace("{target_fights}", str(target_fights(folder)))
            prompt += "\n\n" + blocks([("reader_rules", rules)])
        elif rules and kind == "review_plot":
            prompt += "\n\n" + blocks([("reader_rules", rules)])
        elif rules and kind in ("scene_note", "memory"):
            instructions += (" Describe opportunities and their conditions only; never assume the reader's "
                             "current score, roll, quantity owned or combat outcome.")
        print(f"{kind}: requesting {sid or adventure} ({ledger.model})", flush=True)
        try:
            reply = author.generate(ledger.model, instructions, prompt,
                                    structured=kind if kind in ("memory", "outline", "review_plot") else False,
                                    on_poll=lambda status: ledger.record(kind, sid, status, poll=True))
        except Exception as exc:
            ledger.record(kind, sid, "error")
            if kind == "scene" and context_mode == "full" and "context length exceeded" in str(exc).lower():
                raise ValueError("Full manuscript exceeds the model context. Try --context-mode compact.") from exc
            raise
        ledger.record(kind, sid, reply.status, reply)
        if reply.status != "completed" or not reply.text or not reply.text.strip():
            hint = ""
            if kind == "scene" and context_mode == "full" and reply.detail == "context_length_exceeded":
                hint = " Try --context-mode compact."
            raise ValueError(f"{kind} {sid or ''} not saved: {reply.status}, "
                             f"{reply.detail or 'no usable completion'}.{hint}")
        if reply.tokens is not None:
            print(f"{kind}: {reply.tokens} total tokens")
        return reply.text

    def review_draft(draft, inputs):
        from plot_review import apply_review
        original = folder / "plot.original.md"
        report = folder / "plot.review.md"
        pending = folder / ".plot.review.pending.json"
        canonical = folder / "plot.md"
        if report.exists() or bypass_review:
            return draft
        if not pending.exists():
            if original.exists() and not explicit_review:
                raise ValueError("Plot review was interrupted. Use --review-plot to retry or --no-review-plot to bypass.")
            if not review_enabled:
                return draft
            if not original.exists():
                save(original, draft)
            elif read(original) != draft:
                raise ValueError("Draft changed after interrupted review. Use a fresh directory or --no-review-plot.")
            try:
                raw = request("review_plot", blocks(inputs + [("original_plot", draft)]))
                revised, review = apply_review(draft, raw, review_usage.model)
            except (RuntimeError, ValueError) as exc:
                raise ValueError(f"Plot review failed: {exc}. Draft preserved; retry with --review-plot "
                                 "or continue with --no-review-plot.") from exc
            # Journal both outputs before replacing the canonical file. A local retry is free.
            save(pending, json.dumps({"plot": revised, "report": review}, ensure_ascii=False))
        result = json.loads(read(pending))
        current = read(canonical)
        if current == read(original):
            if current != result["plot"]:
                save(canonical, result["plot"], replace=True)
        elif current != result["plot"]:
            raise ValueError("Plot changed during review; kept your edit. Use --no-review-plot or a fresh directory.")
        save(report, result["report"])
        pending.unlink()
        print(f"Saved {report}; canonical treatment: {canonical}")
        return read(canonical)

    def extract(sid, refresh=False):
        manuscript = read(folder / "scenes" / f"{sid}.md")
        prompt = blocks([("manuscript", manuscript)])
        replacements = []
        for kind, path in [("scene_note", folder / "scene_notes" / f"{sid}.md"),
                           ("memory", folder / "memory" / f"{sid}.json")]:
            if not refresh and path.exists():
                cached = read(path)
                if kind == "memory":
                    SceneMemory.model_validate_json(cached)
                continue
            value = request(kind, prompt, sid)
            if kind == "memory":
                memory = SceneMemory.model_validate_json(value)
                headings = set(re.findall(r"(?m)^##\s+([^\s]+)[ \t]*\r?$", manuscript))
                for entry in memory.entries:
                    if entry.source_passage not in headings:
                        print(f"Warning: {sid} has no heading {entry.source_passage}")
            if refresh:
                replacements.append((path, value))
            else:
                save(path, value)
                print(f"Saved {path}")
        # On refresh neither old output changes until both responses validate.
        restored = []
        try:
            for path, value in replacements:
                previous = path.read_bytes() if path.exists() else None
                save(path, value, replace=True)
                restored.append((path, previous))
        except OSError:
            for path, previous in restored:
                if previous is None:
                    path.unlink()
                else:
                    save(path, previous.decode("utf-8"), replace=True)
            raise
        for path, _ in replacements:
            print(f"Refreshed {path}")

    try:
        if memory_only or refresh_memory:
            written = sorted((p.stem for p in (folder / "scenes").glob("*.md")
                              if re.fullmatch(r"S[0-9]+", p.stem)), key=lambda sid: int(sid[1:]))
            outline_path = folder / "outline.json"
            itinerary = [s["id"] for s in parse_outline(read(outline_path))] if outline_path.exists() else written
            written = [sid for sid in itinerary if sid in written] + [sid for sid in written if sid not in itinerary]
            if refresh_memory:
                if refresh_memory not in written:
                    raise ValueError("Refresh requires an existing manuscript scene ID")
                extract(refresh_memory, refresh=True)
                later = written[written.index(refresh_memory) + 1:]
                print("Later scenes for human review: " + (", ".join(later) or "none"))
            else:
                if not (folder / "scenes").is_dir():
                    raise ValueError(f"No existing manuscript directory: {folder / 'scenes'}")
                for sid in selected(written if until in (None, "all") else itinerary, until or "all"):
                    if sid in written:
                        extract(sid)
            return

        downstream = (folder / "outline.json").exists() or any((folder / "scenes").glob("*.md"))
        if explicit_review and downstream:
            raise ValueError("An outline or manuscript already exists. To review without changing this book, "
                             "use a fresh adventure directory with copies of brief.md and plot.md "
                             "(and combat.json if applicable).")
        brief = folder / "brief.md"
        if not brief.exists():
            save(brief, read(root / "example_brief.md"))
        plan = [("adventure_name", adventure), ("brief", read(brief))]
        for kind, filename in [("plot", "plot.md"), ("outline", "outline.json")]:
            path = folder / filename
            if path.exists():
                value = read(path)
            else:
                value = request(kind, blocks(plan))
                if kind == "outline":
                    outline = json.loads(value)
                    cover = outline.pop("cover", None) if isinstance(outline, dict) else None
                    if cover is not None:
                        value = json.dumps(outline, ensure_ascii=False, indent=2)
                    parse_outline(value)
                    plan_cover(folder, cover)
                save(path, value)
                print(f"Saved {path}")
            if kind == "plot":
                if not downstream:
                    value = review_draft(value, plan)
                if until == "plot":
                    return
            plan.append((kind, value))
        scenes = parse_outline(value)
        ids = [s["id"] for s in scenes]
        requested = selected(ids, until)
        for sid in requested:
            path = folder / "scenes" / f"{sid}.md"
            if not path.exists():
                save(path, request("scene", writer_input(folder, sid, context_mode), sid))
                print(f"Saved {path}")
            extract(sid)
        if requested:
            from gamebook.compiler import compile_book
            from state_plan import plan_state
            book, findings = compile_book(folder)
            for finding in findings:
                print(f"Manuscript review: {finding}")
            if any(f.severity == "error" for f in findings):
                raise ValueError("Fix manuscript errors before compiling mechanics.")
            plan_state(root, folder, book, author=author, model=model, rates=rates)
            if artwork:
                generate_emblem(folder, author)
    finally:
        if review_usage.rows:
            print(f"Plot review ({review_usage.model}):")
            review_usage.report()
        usage.report()
