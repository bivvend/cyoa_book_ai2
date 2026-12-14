import json
import os
from pathlib import Path, PureWindowsPath
import re
import tempfile


from memory import SceneMemory
from usage import Usage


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
    if not isinstance(data, dict) or set(data) != {"scenes"}:
        raise ValueError("Outline must contain only a scenes array")
    scenes = data["scenes"]
    if not isinstance(scenes, list) or len(scenes) < 4:
        raise ValueError("Outline needs at least four scenes")
    for number, scene in enumerate(scenes, 1):
        if (not isinstance(scene, dict) or set(scene) != {"id", "title", "description"}
                or not all(isinstance(v, str) and v.strip() for v in scene.values())
                or scene["id"] != f"S{number:02d}"):
            raise ValueError(f"Invalid outline entry for S{number:02d}")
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
    for i, scene in enumerate(scenes[:index]):
        sid = scene["id"]
        prose = "scenes" if mode == "full" or i == index - 1 else "scene_notes"
        inputs.append((f"{prose}_{sid}", read(folder / prose / f"{sid}.md")))
        memory = SceneMemory.model_validate_json(read(folder / "memory" / f"{sid}.json"))
        lines = [f"[{e.source_passage}] {e.name} ({e.category}) — {e.description}" for e in memory.entries]
        inputs.append((f"memory_{sid}", "\n".join(lines)))
    return blocks(inputs)


def run(root, adventure, until, model, author, *, context_mode="compact", memory_only=False,
        refresh_memory=None, rates=None):
    if (not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", adventure)
            or PureWindowsPath(adventure).is_reserved()):
        raise ValueError("Use a simple adventure directory name, such as tooth")
    stages = ["outline", "S01", "S02", "S03"]
    limit = stages.index(until)
    folder = root / "adventures" / adventure
    usage = Usage(folder, model, context_mode, rates or {})

    def request(kind, prompt, sid=None):
        instructions = read(root / "prompts" / f"{kind}.md")
        print(f"{kind}: requesting {sid or adventure} ({model})", flush=True)
        try:
            reply = author.generate(model, instructions, prompt,
                                    structured=kind if kind in ("memory", "outline") else False,
                                    on_poll=lambda status: usage.record(kind, sid, status, poll=True))
        except Exception as exc:
            usage.record(kind, sid, "error")
            if kind == "scene" and context_mode == "full" and "context length exceeded" in str(exc).lower():
                raise ValueError("Full manuscript exceeds the model context. Try --context-mode compact.") from exc
            raise
        usage.record(kind, sid, reply.status, reply)
        if reply.status != "completed" or not reply.text or not reply.text.strip():
            hint = ""
            if kind == "scene" and context_mode == "full" and reply.detail == "context_length_exceeded":
                hint = " Try --context-mode compact."
            raise ValueError(f"{kind} {sid or ''} not saved: {reply.status}, "
                             f"{reply.detail or 'no usable completion'}.{hint}")
        if reply.tokens is not None:
            print(f"{kind}: {reply.tokens} total tokens")
        return reply.text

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
            if refresh_memory:
                if refresh_memory not in stages[1:]:
                    raise ValueError("Refresh requires S01, S02 or S03")
                extract(refresh_memory, refresh=True)
                later = [sid for sid in stages[1:] if sid > refresh_memory
                         and (folder / "scenes" / f"{sid}.md").exists()]
                print("Later scenes for human review: " + (", ".join(later) or "none"))
            else:
                if not (folder / "scenes").is_dir():
                    raise ValueError(f"No existing manuscript directory: {folder / 'scenes'}")
                for sid in stages[1:limit + 1]:
                    if (folder / "scenes" / f"{sid}.md").exists():
                        extract(sid)
            return

        brief = folder / "brief.md"
        if not brief.exists():
            save(brief, read(root / "example_brief.md"))
        plan = [("brief", read(brief))]
        for kind, filename in [("plot", "plot.md"), ("outline", "outline.json")]:
            path = folder / filename
            if path.exists():
                value = read(path)
            else:
                value = request(kind, blocks(plan))
                if kind == "outline":
                    parse_outline(value)
                save(path, value)
                print(f"Saved {path}")
            plan.append((kind, value))
        for scene in parse_outline(read(folder / "outline.json"))[:limit]:
            sid = scene["id"]
            path = folder / "scenes" / f"{sid}.md"
            if not path.exists():
                save(path, request("scene", writer_input(folder, sid, context_mode), sid))
                print(f"Saved {path}")
            extract(sid)
    finally:
        usage.report()
