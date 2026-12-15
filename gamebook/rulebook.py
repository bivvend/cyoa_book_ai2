"""Optional shared reader text. The adventure setting contains no player state."""
import json


def reader_rules(folder):
    if not (folder / "combat.json").is_file():
        return None
    path = folder.parents[1] / "rules.md"
    text = path.read_bytes().decode("utf-8")
    if not text.strip():
        raise ValueError(f"Empty reader rulebook: {path}")
    return text


def target_fights(folder):
    settings = json.loads((folder / "combat.json").read_text(encoding="utf-8-sig"))
    if not isinstance(settings, dict):
        raise ValueError("combat.json must be an object")
    target = settings.get("target_fights", 6)
    if type(target) is not int or target < 0:
        raise ValueError("target_fights must be a non-negative integer")
    return target
