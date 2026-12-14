"""Selective artwork: local plans and immutable versions, independent of narrative state."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import uuid

from gamebook.compiler import atomic_write, compile_book


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def style_text(root, style):
    if not isinstance(style, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", style):
        raise ValueError("Invalid style preset name")
    text = (root / "prompts/art_styles" / (style + ".md")).read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError("Empty art style")
    return text


def validate(items, book, budget):
    if type(budget) is not int or budget < 0:
        raise ValueError("Active illustration count must be a nonnegative integer")
    if not isinstance(items, list) or len(items) > budget:
        raise ValueError("Placement list exceeds the active budget or is not a list")
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip()
                                                  for k in ("passage_id", "reason", "prompt")):
            raise ValueError("Each placement needs a passage_id, reason and subject prompt")
        pid = item["passage_id"]
        if pid not in book.passages or pid in seen:
            raise ValueError(f"Duplicate or unwritten placement: {pid}")
        seen.add(pid)


def plan_art(root, folder, book, author, *, count, style, model, settings, rates, replan=False):
    from usage import Usage
    path = folder / "illustrations/plan.json"
    old = load(path) if path.exists() else {}
    if count < 0:
        raise ValueError("--count cannot be negative")
    retained = [] if replan else old.get("placements", [])
    if len(retained) > count:
        raise ValueError("Lower budget would drop placements. Edit plan.json first or explicitly --replan.")
    validate(retained, book, count)
    shared = style_text(root, style)
    ids = list(book.passages)
    plan = dict(count=count, style=style, text_model=model, image=old.get("image", settings),
                written_ids=ids, placements=retained.copy())
    needed = min(count, len(ids)) - len(retained)
    if needed and (replan or old != plan):
        usage = Usage(folder, model, "art", rates)
        def ask(instruction, payload):
            try:
                reply = author.generate(model, instruction, encoded(payload), structured="placements",
                                        on_poll=lambda status: usage.record("art_plan", None, status, poll=True))
            except Exception:
                usage.record("art_plan", None, "error")
                raise
            usage.record("art_plan", None, reply.status, reply)
            if reply.detail == "context_length_exceeded":
                raise ValueError("Model context length exceeded")
            if reply.status != "completed":
                raise ValueError(f"Art planner returned {reply.status}: {reply.detail}")
            result = json.loads(reply.text)
            if not isinstance(result, dict) or "placements" not in result:
                raise ValueError("Art planner omitted placements")
            return result["placements"]

        old_ids = set(old.get("written_ids", []))
        passages = [dict(id=p.id, scene=p.scene, body=p.body,
                         choices=[dict(label=c.label, target=c.target) for c in p.choices])
                    for p in book.passages.values()]
        common = dict(plot=(folder / "plot.md").read_text(encoding="utf-8"), style=shared,
                      additional_count=needed, total_budget=count, retained=retained,
                      newly_written=[pid for pid in ids if pid not in old_ids] if old else [])
        instruction = (root / "prompts/art_plan.md").read_text(encoding="utf-8")
        try:
            try:
                added = ask(instruction, dict(common, passages=passages))
            except ValueError as exc:
                if str(exc) != "Model context length exceeded":
                    raise
                print("Full art context too large. Shortlisting from scene notes and the complete passage index.")
                notes = {}
                for scene in book.scenes:
                    note = folder / "scene_notes" / (scene.id + ".md")
                    if note.exists():
                        notes[scene.id] = note.read_text(encoding="utf-8")
                candidates = ask(instruction + "\nShortlist additional passage IDs only. Use empty prompt strings.",
                                 dict(common, notes=notes, index=[(p["scene"], p["id"]) for p in passages]))
                if not isinstance(candidates, list) or any(not isinstance(c, dict) for c in candidates):
                    raise ValueError("Invalid shortlist")
                chosen = [c.get("passage_id") for c in candidates]
                if (any(pid not in ids for pid in chosen) or len(set(chosen)) != len(chosen)
                        or len(chosen) > needed or set(chosen).intersection(x["passage_id"] for x in retained)):
                    raise ValueError("Invalid shortlist IDs")
                added = ask(instruction, dict(common, passages=[p for p in passages if p["id"] in chosen])) if chosen else []
                validate(added, book, needed)
                if any(x["passage_id"] not in chosen for x in added):
                    raise ValueError("Planner returned a passage outside the verified shortlist")
            validate(added, book, needed)
            plan["placements"].extend(added)
            validate(plan["placements"], book, count)
        finally:
            usage.report()
    if old != plan:
        if old:
            atomic_write(path.parent / "history" / (uuid.uuid4().hex + ".json"), encoded(old))
        atomic_write(path, encoded(plan))
    print(path)
    for item in plan["placements"]:
        pid = item["passage_id"]
        print(f"{pid}: {item['prompt']}")
        versions = path.parent / "assets" / pid
        if versions.exists():
            _, status = asset(versions, image_request(plan, shared, item))
            if status:
                print(f"Warning: {pid}: {status}")

    if len(plan["placements"]) < count:
        print(f"Warning: {count - len(plan['placements'])} unfilled slot(s).")
    return plan


def image_request(plan, shared, item):
    settings = plan.get("image")
    if not isinstance(settings, dict) or not all(isinstance(settings.get(k), str) and settings[k].strip()
                                               for k in ("model", "size", "quality")):
        raise ValueError("Invalid image settings in plan")
    return dict(model=settings["model"], size=settings["size"], quality=settings["quality"],
                prompt=shared + "\n\n" + item["prompt"], output_format="png", n=1)


def signature(request):
    return hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def inspect_image(data):
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG":
            raise ValueError("Expected PNG image")
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return image.size


def asset(directory, request):
    """Select the newest version of this exact request, never a different paid variant."""
    versions = sorted(directory.glob("v*-*"), reverse=True)
    for version in versions:
        if not version.name.endswith("-" + signature(request)):
            continue
        path = version / "image.png"
        try:
            if load(version / "request.json") != request:
                raise ValueError("request mismatch")
            data = path.read_bytes()
            size = inspect_image(data)
        except (ValueError, OSError, SyntaxError) as exc:
            return None, f"corrupt asset {path} ({type(exc).__name__})"
        return (path, size), ""
    return None, "stale artwork" if versions else "missing artwork"


def generate_version(directory, request, author, usage, stage, scene=None):
    directory.mkdir(parents=True, exist_ok=True)
    numbers = [int(v.name[1:].split("-")[0]) for v in directory.glob("v[0-9]*-*")]
    version = directory / f"v{max(numbers, default=0)+1:06}-{signature(request)}"
    try:
        reply = author.image(request)
        data = base64.b64decode(reply.text, validate=True)
        inspect_image(data)
        # Same-volume directory rename publishes image and exact request together.
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            bundle = Path(tmp) / "bundle"
            bundle.mkdir()
            (bundle / "image.png").write_bytes(data)
            (bundle / "request.json").write_text(encoded(request), encoding="utf-8")
            bundle.rename(version)
    except Exception as exc:
        usage.record(stage, scene, "error")
        raise RuntimeError(f"{directory.name}: image attempt may have incurred a charge; stopped without retry ({exc})") from exc
    usage.record(stage, scene, "completed", reply)
    return version / "image.png"


def generate_art(root, folder, book, author, *, limit=None, only=None, regenerate=False):
    from PIL import Image  # Check the decoder before spending.
    from usage import Usage
    if limit is not None and limit < 0:
        raise ValueError("--limit cannot be negative")
    if regenerate and not only:
        raise ValueError("Regeneration requires one named passage")
    base = folder / "illustrations"
    plan = load(base / "plan.json")
    items = plan["placements"]
    validate(items, book, plan["count"])
    shared = style_text(root, plan["style"])
    if only and only not in [i["passage_id"] for i in items]:
        raise ValueError(f"No placement for {only}")
    spent = generated = reused = 0
    usage = Usage(folder, plan["image"]["model"], "art", {})
    try:
        for item in items:
            pid = item["passage_id"]
            if only and pid != only:
                continue
            directory = base / "assets" / pid
            request = image_request(plan, shared, item)
            found, status = asset(directory, request)
            if found and not regenerate:
                reused += 1
                print("Reused", found[0])
                continue
            if status not in ("", "missing artwork") and not regenerate:
                print(f"Warning: {pid}: {status}; use --only {pid} --regenerate to replace explicitly.")
                continue
            if limit is not None and spent >= limit:
                continue
            spent += 1
            path = generate_version(directory, request, author, usage, "art_image", book.passages[pid].scene)
            generated += 1
            print("Saved", path)
    finally:
        print(f"Images: {generated} generated, {reused} reused, {spent} attempted.")


def pdf_art(root, folder, book):
    base = folder / "illustrations"
    images = {}
    try:
        plan = load(base / "plan.json")
        shared = style_text(root, plan["style"])
        for item in plan["placements"]:
            pid = item["passage_id"]
            if pid not in book.passages:
                print(f"Warning: unmatched art placement {pid}")
                continue
            found, message = asset(base / "assets" / pid, image_request(plan, shared, item))
            if found:
                images[pid] = found
            else:
                print(f"Warning: {pid}: {message}; printing text only")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"Warning: cannot resolve illustration plan: {exc}; unavailable artwork omitted")
    return images


def art_command(root, args):
    from ai import Author
    from config import ART_COUNT, ART_IMAGE, ART_STYLE, MODEL_RATES, OPENAI_MODEL
    from gamebook.cli import adventure_folder
    folder = adventure_folder(root, args.adventure)
    book, findings = compile_book(folder)
    for finding in findings:
        print(finding)
    if any(f.severity == "error" for f in findings):
        raise ValueError("Resolve manuscript errors before planning or generating illustrations")
    if args.art == "plan-art":
        path = folder / "illustrations/plan.json"
        old = load(path) if path.exists() else {}
        plan_art(root, folder, book, Author(), count=args.count if args.count is not None else old.get("count", ART_COUNT),
                 style=args.style or old.get("style", ART_STYLE), settings=ART_IMAGE, model=OPENAI_MODEL,
                 rates=MODEL_RATES.get(OPENAI_MODEL, {}), replan=args.replan)
    else:
        generate_art(root, folder, book, Author(), limit=args.limit, only=args.only, regenerate=args.regenerate)
