"""Editorial front matter and explicit, independently cached artwork requests."""
import re

from gamebook.rulebook import reader_rules
from gamebook.compiler import atomic_write, compile_book
from illustrations import asset, encoded, generate_version, image_request, inspect_image, load, style_text


def record(properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


def front_schema():
    string = {"type": "string"}
    fields = {k: string for k in ("title", "subtitle", "hook", "how_to_play", "cover_prompt", "sheet_prompt")}
    fields["areas"] = dict(type="array", items=record(dict(name=string, weight={"type": "integer"},
                                            entries=dict(type="array", items=string))))
    return record(fields)


def validate(plan):
    for key in ("title", "hook", "cover_prompt", "sheet_prompt"):
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            raise ValueError(f"Missing front plan field: {key}")
    for key in ("subtitle", "byline", "running_title"):
        if not isinstance(plan.get(key, ""), str):
            raise ValueError(f"Invalid front plan field: {key}")
    areas = plan.get("areas")
    if not isinstance(areas, list) or not areas:
        raise ValueError("Provide at least one writing area")
    for area in areas:
        if (not isinstance(area, dict) or not isinstance(area.get("name"), str) or not area["name"].strip()
                or type(area.get("weight")) is not int or area["weight"] < 1
                or not isinstance(area.get("entries"), list)
                or not all(isinstance(e, str) and e.strip() for e in area["entries"])):
            raise ValueError("Each writing area needs a name, positive integer weight and list of entries")


def load_plan(folder):
    path = folder / "front_matter/plan.json"
    if not path.exists():
        raise ValueError(f"Missing {path}; run --plan-front first")
    plan = load(path)
    validate(plan)
    return plan


MECHANIC = re.compile(r"\b(record|note|mark|write|sheet|keyword|cross off|remove|deduct|erase|pay|spend|"
                      r"subtract|add|tick|spend|wound|injury|injuries|test|roll|dice|lose|gain|carry|carrying|equipment|keep|kept|surrender|have|know|remember|take)\b", re.I)


def editor_input(folder, book, title):
    inputs = {name: (folder / filename).read_text(encoding="utf-8") for name, filename in
              [("brief", "brief.md"), ("plot", "plot.md"), ("outline", "outline.json")]}
    rules = reader_rules(folder)
    if rules:
        inputs["reader_rules"] = rules
    first = book.passages[book.start]
    inputs.update(requested_title=title, adventure_id=folder.name,
                  opening=dict(id=first.id, preamble=next(s.preamble for s in book.scenes if s.id == first.scene),
                               body=first.body, choices=[c.label for c in first.choices]))
    examples = {}
    for p in book.passages.values():
        chunks = re.split(r"\r?\n\s*\r?\n", p.body) + [c.label for c in p.choices]
        found = [s.strip() for s in chunks if MECHANIC.search(s)]
        if found:
            examples[p.id] = found
    return encoded(dict(inputs, written_mechanics=examples))


def plan_front(root, folder, book, author, model, settings, rates, title=None):
    from usage import Usage
    base = folder / "front_matter"
    path = base / "plan.json"
    how = base / "how_to_play.md"
    if path.exists():
        plan = load_plan(folder)
        if title:
            plan["title"] = title
            atomic_write(path, encoded(plan))
        print("Using", path)
        return plan
    import json
    usage = Usage(folder, model, "front", rates)
    prompt = editor_input(folder, book, title)
    instruction = (root / "prompts/front_plan.md").read_text(encoding="utf-8")
    try:
        reply = author.generate(model, instruction, prompt, structured="front",
                                on_poll=lambda status: usage.record("front_plan", None, status, poll=True))
    except Exception:
        usage.record("front_plan", None, "error")
        raise
    usage.record("front_plan", None, reply.status, reply)
    if reply.status != "completed":
        raise ValueError(f"Front plan not saved: {reply.status}")
    plan = json.loads(reply.text)
    prose = plan.pop("how_to_play", None)
    if not isinstance(prose, str) or not prose.strip():
        raise ValueError("Missing how-to-play prose")
    if title:
        plan["title"] = title
    plan.update(byline="", running_title="", sheet_paper="A4", image=settings,
                styles={"cover": "front_cover", "sheet": "front_sheet"})
    validate(plan)
    if not how.exists():
        atomic_write(how, prose.strip() + "\n")
    atomic_write(path, encoded(plan))
    print("Saved", path, "and instructions at", how)
    return plan


def front_asset(root, folder, plan, kind):
    base = folder / "front_matter"
    directory = base / "assets" / kind
    request = image_request(plan, style_text(root, plan["styles"][kind]), {"prompt": plan[kind + "_prompt"]})
    local = base / (kind + "_art.png")
    if local.exists():
        try:
            inspect_image(local.read_bytes())
        except (ValueError, OSError, SyntaxError):
            return request, None, f"corrupt local override: {local}"
        return request, local, "local override"
    found, status = asset(directory, request)
    return request, found[0] if found else None, status


def generate_front(root, folder, author, only=None, regenerate=False):
    from PIL import Image  # Verify decoder availability before an image request.
    from usage import Usage
    plan = load_plan(folder)
    for kind in ([only] if only else ["cover", "sheet"]):
        request, existing, status = front_asset(root, folder, plan, kind)
        if status == "local override" or (existing and not regenerate):
            print("Reused", existing)
        elif status.startswith("corrupt local") or (not regenerate and status != "missing artwork"):
            print(f"Warning: {kind}: {status}; correct the local file or explicitly regenerate this asset.")
        else:
            usage = Usage(folder, request["model"], "front", {})
            path = generate_version(folder / "front_matter/assets" / kind, request, author, usage, "front_" + kind)
            print("Saved", path)


def front_command(root, args):
    from ai import Author
    from config import FRONT_IMAGE, MODEL_RATES, OPENAI_MODEL
    from gamebook.cli import adventure_folder
    folder = adventure_folder(root, args.adventure)
    if args.art == "generate-front-art":
        generate_front(root, folder, Author(), args.only, args.regenerate)
        return
    book, findings = compile_book(folder)
    errors = [str(f) for f in findings if f.severity == "error"]
    if errors:
        raise ValueError("\n".join(errors))
    plan_front(root, folder, book, Author(), OPENAI_MODEL, FRONT_IMAGE,
               MODEL_RATES.get(OPENAI_MODEL, {}), args.title)
