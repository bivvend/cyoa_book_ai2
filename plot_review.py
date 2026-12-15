"""Apply a small editorial response to the original offsets, never by fuzzy matching."""
import json
import re

FIELDS = ("find", "replace", "reason")
SCHEMA = {
    "type": "json_schema", "name": "plot_review", "strict": True,
    "schema": {"type": "object", "additionalProperties": False, "required": ["edits", "editor_note"],
               "properties": {"editor_note": {"type": "string"}, "edits": {
                   "type": "array", "maxItems": 5, "items": {
                       "type": "object", "required": list(FIELDS), "additionalProperties": False,
                       "properties": {key: {"type": "string"} for key in FIELDS}}}}}
}


def headings(text):
    """Include setext title/underline pairs as well as ATX heading lines."""
    lines = text.splitlines()
    result = []
    for i, line in enumerate(lines):
        if re.match(r"^ {0,3}#{1,6}(?:\s|$)", line.lstrip("\ufeff")):
            result.append(line)
        elif i and lines[i-1].strip() and re.fullmatch(r" {0,3}(?:=+|-+)[ \t]*", line):
            result.append((lines[i-1], line))
    return result


def apply_review(draft, raw, model):
    data = json.loads(raw)
    if (not isinstance(data, dict) or not isinstance(data.get("edits"), list)
            or not isinstance(data.get("editor_note"), str)):
        raise ValueError("Invalid plot review envelope")
    accepted = []
    report = [f"# Plot review\n\nModel: {model}"]
    titles = headings(draft)
    for index, edit in enumerate(data["edits"], 1):
        if not isinstance(edit, dict) or not all(isinstance(edit.get(k), str) for k in FIELDS):
            raise ValueError(f"Invalid plot review edit {index}")
        old, new, reason = (edit[k] for k in FIELDS)
        start = draft.find(old)
        end = start + len(old)
        if index > 5:
            skip = "over five-edit limit"
        elif not all(s.strip() for s in (old, new, reason)) or old == new:
            skip = "empty or unchanged edit"
        elif any(len(s.split()) > 120 or re.search(r"\n[ \t\r]*\n", s.replace("\r\n", "\n").replace("\r", "\n"))
                 for s in (old, new)):
            skip = "exceeds single-paragraph or 120-word limit"
        elif start < 0:
            skip = "missing exact anchor"
        elif draft.find(old, start + 1) >= 0:
            skip = "ambiguous anchor"
        elif any(start < b and a < end for a, b, _ in accepted):
            skip = "overlaps an earlier accepted edit"
        else:
            trial = sorted([*accepted, (start, end, new)], reverse=True)
            candidate = draft
            for a, b, replacement in trial:
                candidate = candidate[:a] + replacement + candidate[b:]
            skip = "" if headings(candidate) == titles else "would change a heading"
        if not skip:
            accepted.append((start, end, new))
        status = "Skipped: " + skip if skip else "Applied"
        report.append(f"## {index}. {status}\n\nReason: {reason}\n\nBefore:\n\n{old}\n\nAfter:\n\n{new}")
    revised = draft
    for a, b, replacement in sorted(accepted, reverse=True):
        revised = revised[:a] + replacement + revised[b:]
    report.insert(1, f"Applied: {len(accepted)}. Skipped: {len(data['edits'])-len(accepted)}.")
    if data["editor_note"].strip():
        report.append("## Editor's note\n\n" + data["editor_note"])
    return revised, "\n\n".join(report) + "\n"
