"""Optional presentation metadata. Never part of the manuscript or game state."""
import json
from pathlib import Path
import re

from .compiler import atomic_write


def metadata(path):
    """Read optional art inputs defensively; malformed art never prevents play."""
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(value, dict):
            fields = {k: v.strip() for k, v in value.items() if isinstance(v, str) and v.strip()}
            if "count" in value:
                fields["count"] = value["count"]
            return fields
    except (OSError, ValueError):
        pass
    return {}


def plan_cover(folder, suggestion):
    """Keep the planner's art direction out of the structured story outline."""
    path = folder / "illustrations/cover.json"
    if path.exists() or not isinstance(suggestion, dict):
        return
    plan = {k: v.strip() for k in ("title", "motif")
            if isinstance(v := suggestion.get(k), str) and v.strip()}
    if plan:
        atomic_write(path, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")


def generate_emblem(folder, author):
    import config
    from illustrations import generate_version, signature
    from usage import Usage

    base = folder / "illustrations"
    plan = metadata(base / "cover.json")
    motif = plan.get("motif")
    if not motif or plan.get("image") or not config.ART_COUNT or not config.EMBLEM_ENABLED:
        return
    if metadata(base / "plan.json").get("count") == 0:
        return
    # Claim this paid attempt before sending, including in the lost-reply case.
    # A change of subject is intentional; a later chapter must not buy a new image.
    directory = base / "emblems" / signature(motif)
    try:
        from PIL import Image  # Check the decoder before spending.
        directory.mkdir(parents=True, exist_ok=False)
        request = {**config.ART_IMAGE, "size": "1024x1024", "background": "transparent",
                   "output_format": "png", "n": 1, "prompt": (
                       f"One centred antique gilt bookbinding engraving of {motif}. "
                       "Bold readable metallic gold silhouette, sparse fine etched interior detail, "
                       "symmetrical where appropriate, clear open spaces and a small clear margin. "
                       "Isolated on transparent background. No words, letters, surrounding frame, "
                       "leather, scenery, jewels or drop shadow.")}
        usage = Usage(folder, request["model"], "art", config.MODEL_RATES.get(request["model"], {}))
        print(f"Generating cover emblem: {motif}", flush=True)
        image = generate_version(directory, request, author, usage, "emblem")
        print(f"Saved {image}")
    except FileExistsError:
        return
    except (ImportError, OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Warning: using the local cover monogram ({exc})")


def endpaper_art(folder):
    """Use the raw print cover, without the PDF's lettering or sheet artwork."""
    if not folder:
        return None
    from front_matter import front_asset, load_plan
    from illustrations import inspect_image

    base = folder / "front_matter"
    try:
        image = base / "cover_art.png"
        if image.is_file():
            # A hand-supplied painting needs no generated print plan.
            inspect_image(image.read_bytes())
        elif (base / "plan.json").is_file():
            root = Path(__file__).resolve().parents[1]
            _, image, _ = front_asset(root, folder, load_plan(folder), "cover")
        else:
            return None
        if image and image.resolve() == folder.resolve() / image.relative_to(folder):
            return image
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, AttributeError, RuntimeError):
        # Broken optional print assets must never prevent browser play.
        pass
    return None


def presentation(folder, fallback):
    """Return only public lettering and one local PNG, never planner instructions."""
    if not folder:
        return {"title": fallback}, None
    from illustrations import signature

    base = folder / "illustrations"
    plan = metadata(base / "cover.json")
    title = metadata(folder / "front_matter/plan.json").get("title") or plan.get("title")
    if not title:
        try:
            brief = (folder / "brief.md").read_text(encoding="utf-8-sig")
            heading = re.search(r"^#[ \t]+(.+)$", brief, re.MULTILINE)
            if heading:
                title = heading[1].strip()
        except (OSError, ValueError):
            pass
    info = {"title": title or fallback, "teaser": plan.get("teaser", "")}
    try:
        if "image" in plan:
            name = plan["image"]
            if not re.fullmatch(r"[\w .-]+\.png", name, re.I):
                return info, None
            image = base / name
        elif "motif" in plan:
            directory = base / "emblems" / signature(plan["motif"])
            image = next(directory.glob("v*-*/image.png"), None)
        else:
            image = None
        if image and image.is_file() and image.resolve() == folder.resolve() / image.relative_to(folder):
            return info, image
    except (OSError, ValueError, RuntimeError):
        pass
    return info, None
