"""Build one ordered index for checking, exporting and playing."""
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import tempfile

from .parser import Finding, Passage, Scene, parse_scene


@dataclass
class Book:
    title: str
    start: str = "S01_start"
    format_version: int = 2
    scenes: list[Scene] = field(default_factory=list)
    passages: dict[str, Passage] = field(default_factory=dict)
    continuations: list[str] = field(default_factory=list)


def walk(seeds, edges):
    distance = dict.fromkeys(seeds, 0)
    queue = deque(distance)
    while queue:
        node = queue.popleft()
        for target in edges.get(node, ()):
            if target not in distance:
                distance[target] = distance[node] + 1
                queue.append(target)
    return distance


def ending_report(book):
    passages = book.passages.values()
    endings = {p.id for p in passages if p.ending}
    edges = {p.id: {c.target for c in p.choices} for p in passages}
    distance = walk([book.start], edges)
    shortest = min((distance[e] for e in endings if e in distance), default="none yet")
    yield (f"{len(endings)} terminal passages in {len({p.scene for p in passages if p.ending})} scenes; "
           f"{sum(bool(targets & endings) for targets in edges.values())} passages link directly to an ending.")
    yield (f"Shortest distance to a reachable ending (choice selections): {shortest}. "
           f"Unmarked passages without choices: {sum(not p.ending and not p.choices for p in passages)}. "
           "Links only; Adventure Sheet conditions are not evaluated.")
    for p in passages:
        if p.ending:
            yield f"Ending: {p.id} ({p.file}:{p.line})"


def diagnose(book, expected, findings):
    edges = defaultdict(set)
    reverse = defaultdict(set)
    exits = set()
    if book.start not in book.passages:
        findings.append(Finding("error", f"scenes/{book.start.split('_')[0]}.md", 1, book.start, "Missing start"))
    for p in book.passages.values():
        def report(severity, line, msg):
            findings.append(Finding(severity, p.file, line, p.id, msg))

        if p.ending:
            exits.add(p.id)
        elif not p.choices:
            report("warning", p.end_line, "No choices or ending marker")
        seen = set()
        for c in p.choices:
            if (c.label, c.target) in seen:
                report("warning", c.line, "Duplicate choice")
            seen.add((c.label, c.target))
            if c.target in book.passages:
                edges[p.id].add(c.target)
                reverse[c.target].add(p.id)
            elif c.target == expected:
                exits.add(p.id)
                if expected not in book.continuations:
                    book.continuations.append(expected)
                report("info", c.line, f"Unwritten continuation: {expected}")
            else:
                report("error", c.line, f"Broken target: {c.target}")
    reachable = walk([book.start], edges).keys() & book.passages.keys()
    trapped = reachable - walk(exits, reverse).keys()
    for p in book.passages.values():
        if p.id not in reachable:
            findings.append(Finding("warning", p.file, p.line, p.id, "Unreachable by links"))
        if p.id in trapped:
            # Weakly connected components of the affected region, not one alarm per predecessor.
            stack = [p.id]
            count = 0
            while stack:
                node = stack.pop()
                if node in trapped:
                    trapped.remove(node)
                    count += 1
                    stack.extend(edges[node] | reverse[node])
            findings.append(Finding("warning", p.file, p.line, p.id,
                                    f"No path to an ending or continuation ({count} linked passages)"))


def compile_book(folder):
    findings = []
    book = Book(folder.name)
    files = {p.stem: p for p in (folder / "scenes").glob("*.md") if re.fullmatch(r"S[0-9]+", p.stem)}
    order = sorted(files, key=lambda sid: (int(sid[1:]), sid))
    outline = folder / "outline.json"
    plan = []
    if outline.exists():
        try:
            data = json.loads(outline.read_bytes().decode("utf-8-sig"))
            plan = [s["id"] for s in data["scenes"]]
            if not all(isinstance(s, str) for s in plan) or len(set(plan)) != len(plan):
                raise ValueError("invalid or duplicate scene IDs")
        except (ValueError, KeyError, TypeError) as exc:
            plan = []
            findings.append(Finding("warning", outline.name, getattr(exc, "lineno", 1), "",
                                    "Invalid outline; using natural scene order"))
        if plan:
            extras = [s for s in order if s not in plan]
            for sid in extras:
                findings.append(Finding("warning", f"scenes/{sid}.md", 1, "", "Written scene absent from outline"))
            order = [s for s in plan if s in files] + extras
    expected = None
    if plan:
        book.start = plan[0] + "_start"
        missing = next((i for i, sid in enumerate(plan) if sid not in files), len(plan))
        if any(sid in files for sid in plan[missing:]):
            findings.append(Finding("warning", f"scenes/{plan[missing]}.md", 1, "", "Gap before later written scenes"))
        elif 0 < missing < len(plan):
            expected = plan[missing] + "_start"
    else:
        next_no = 1
        while f"S{next_no:02}" in files:
            next_no += 1
        next_sid = f"S{next_no:02}"
        if any(int(s[1:]) > next_no for s in files):
            findings.append(Finding("warning", f"scenes/{next_sid}.md", 1, "", "Gap before later written scenes"))
        elif next_no > 1:
            expected = next_sid + "_start"
    for sid in order:
        filename = f"scenes/{sid}.md"
        raw = files[sid].read_bytes()
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            line = len(re.findall(rb"\r\n|\r|\n", raw[:exc.start])) + 1
            findings.append(Finding("error", filename, line, "", "Invalid UTF-8"))
            continue
        scene, passages = parse_scene(sid, filename, source, findings)
        book.scenes.append(scene)
        for p in passages:
            if p.id in book.passages:
                prev = book.passages[p.id]
                findings.append(Finding("error", filename, p.line, p.id,
                                        f"Duplicate ID; first defined at {prev.file}:{prev.line}"))
            else:
                book.passages[p.id] = p
    diagnose(book, expected, findings)
    return book, findings


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with temp.open("wb") as stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def paragraph_fragments(lines):
    """Attach separators to adjacent content, retaining the physical start line."""
    result = []
    previous_kind = None
    for number, fragment in enumerate(lines, 1):
        kind, raw = fragment["kind"], fragment["raw"]
        if result and (kind in ("blank", "separator") or kind == previous_kind == "body"):
            result[-1]["raw"] += raw
        else:
            result.append({"line": number, "kind": kind, "raw": raw})
        previous_kind = kind
    return result


def export(book, folder, graph=False):
    path = folder / "build" / ("gamebook.dot" if graph else "gamebook.json")
    if graph:
        lines = ["digraph gamebook {"]
        for pid in book.continuations:
            lines.append(f'  "{pid}" [shape=box,style=dashed];')
        for p in book.passages.values():
            lines.append(f'  "{p.id}" [shape={"doublecircle" if p.ending else "ellipse"}];')
            for i, c in enumerate(p.choices, 1):
                lines.append(f'  "{p.id}" -> "{c.target}" [label="{i}"];')
        text = "\n".join(lines + ["}"])
    else:
        data = asdict(book)
        for scene in data["scenes"]:
            scene["fragments"] = paragraph_fragments(scene["fragments"])
        text = json.dumps(data, ensure_ascii=False, indent=2)
    atomic_write(path, text + "\n")
    return path
