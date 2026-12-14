"""Parse physical source lines. Fragment indices are one-based source line numbers."""
from dataclasses import dataclass, field
import re

ID = r"S[0-9]+_[A-Za-z0-9_-]+"
HEADING = re.compile(r"^##[ \t]+(" + ID + r")[ \t]*$")
CHOICE = re.compile(r"^ {0,3}[-*+][ \t]+(.+)\s+->[ \t]+(" + ID + r")[ \t]*$")


@dataclass
class Finding:
    severity: str
    file: str
    line: int
    passage: str
    message: str

    def __str__(self):
        return f"{self.severity}: {self.file}:{self.line} {self.passage} {self.message}"


@dataclass
class Choice:
    label: str
    target: str
    line: int
    raw: str


@dataclass
class Passage:
    id: str
    scene: str
    file: str
    line: int
    end_line: int
    body: str
    choices: list[Choice]
    ending: bool


@dataclass
class Scene:
    id: str
    file: str
    title: str = ""
    preamble: str = ""
    fragments: list[dict] = field(default_factory=list)


def parse_scene(sid, filename, source, findings):
    scene = Scene(sid, filename)
    fence = ""
    headings = []
    matches = {}
    # Split only at physical newlines, not Unicode paragraph/line separators.
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source)
    for i, raw in enumerate(lines):
        value = raw.rstrip("\r\n")
        if i == 0:
            value = value.removeprefix("\ufeff")
        kind = "body"
        marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})(.*)$", value)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker:
            fence = marker[1]
        elif heading := HEADING.fullmatch(value):
            kind = "heading"
            headings.append((i, heading[1]))
        elif not headings and value.startswith("# ") and not scene.title:
            kind = "title"
            scene.title = value[2:].strip()
        elif choice := CHOICE.fullmatch(value):
            kind = "candidate"
            matches[i] = choice
        elif not value.strip():
            kind = "blank"
        elif value.strip() == "**The End**":
            kind = "ending"
        elif value.startswith("##") or (re.match(r"^\s*[-*+]\s", value) and
                                         ("->" in value or "→" in value)):
            findings.append(Finding("warning", filename, i + 1, headings[-1][1] if headings else "",
                                    "Suspicious syntax retained as prose"))
        scene.fragments.append({"kind": kind, "raw": raw})
    pre_end = headings[0][0] if headings else len(lines)
    scene.preamble = "".join(lines[:pre_end]).removeprefix("\ufeff")
    if scene.preamble.strip() and not headings:
        findings.append(Finding("warning", filename, 1, "", "Unassigned preamble; no passage headings"))
    passages = []
    for n, (start, pid) in enumerate(headings):
        end = headings[n+1][0] if n+1 < len(headings) else len(lines)
        cursor = end
        while cursor > start+1 and scene.fragments[cursor-1]["kind"] in ("candidate", "blank"):
            cursor -= 1
        choices = []
        body = []
        ending = False
        for i in range(start+1, end):
            fragment = scene.fragments[i]
            if i >= cursor and i in matches:
                label, target = matches[i].groups()
                choices.append(Choice(label, target, i+1, lines[i]))
                fragment["kind"] = "choice"
            elif choices and fragment["kind"] == "blank":
                fragment["kind"] = "separator"
            else:
                ending |= fragment["kind"] == "ending"
                body.append(lines[i])
        passages.append(Passage(pid, sid, filename, start+1, end, "".join(body), choices, ending))
    for i in matches:
        if scene.fragments[i]["kind"] == "candidate":
            scene.fragments[i]["kind"] = "body"
            pid = next((pid for start, pid in reversed(headings) if start < i), "")
            findings.append(Finding("warning", filename, i+1, pid, "Non-trailing choice retained as prose"))
    if fence:
        findings.append(Finding("warning", filename, len(lines), "", "Unclosed Markdown fence"))
    return scene, passages
