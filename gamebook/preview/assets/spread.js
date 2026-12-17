// Build detached surfaces; mounting a spread and handling navigation belong to the caller.
function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function art(filename, className) {
  const image = element("img", className);
  image.alt = "";
  image.addEventListener("error", () => image.remove());
  image.src = filename.startsWith("/api/illustrations/")
    ? filename : new URL(encodeURIComponent(filename), import.meta.url);
  return image;
}

// Only the manuscript's emphasis markers are markup. Never parse HTML.
function inline(text, plain) {
  if (plain) return text;
  const fragment = document.createDocumentFragment();
  const markers = /(\*{1,3})(?=\S)(.+?)(?<=\S)\1|(?<!\w)(_{1,3})(?=\S)(.+?)(?<=\S)\3(?!\w)/g;
  let start = 0;
  for (const match of text.matchAll(markers)) {
    fragment.append(text.slice(start, match.index));
    const count = (match[1] ?? match[3]).length;
    const content = match[2] ?? match[4];
    const emphasis = document.createElement(count === 1 ? "em" : "strong");
    if (count === 3) emphasis.append(element("em", "", content));
    else emphasis.textContent = content;
    fragment.append(emphasis);
    start = match.index + match[0].length;
  }
  fragment.append(text.slice(start));
  return fragment;
}

// Live section IDs have no printed number. This decorative FNV-1a hash
// is stable across visits, but is never a routing key.
function pageNumber(section) {
  if (/^\d+$/.test(section)) return section;
  let hash = 2166136261;
  for (const char of section) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
  return String(1 + (hash >>> 0) % 999);
}

export function renderNarrative(view, onChoice, { plain = false } = {}) {
  const page = element("article", "page narrative");
  const ink = element("div", "ink");
  const number = pageNumber(view.section);
  const heading = element("h1", "section", number);
  heading.tabIndex = -1;
  ink.append(heading);
  if (!plain && view.illustration) {
    ink.append(art(view.illustration, "illustration"));
  }
  for (const text of view.paragraphs) {
    const paragraph = element("p", "prose");
    paragraph.append(inline(text, plain));
    ink.append(paragraph);
  }
  const choices = element("div", "choices");
  for (const choice of view.ended ? [] : view.choices) {
    const button = element("button", "choice");
    const label = document.createElement("span");
    label.append(inline(choice.text, plain));
    button.append(label);
    button.type = "button";
    button.addEventListener("click", event => {
      // A fast landing (notably reduced motion) can put a new button under
      // the second click of the same gesture. Keyboard clicks have detail 0.
      if (event.detail <= 1) onChoice(choice.id);
    });
    choices.append(button);
  }
  if (view.pending) ink.append(element("p", "prose", "The current manuscript ends here."));
  if (!view.ended && !view.choices.length) {
    ink.append(element("p", "prose", `No actions available in section ${number}.`));
  }
  if (choices.childElementCount) ink.append(choices);
  page.append(ink);
  return page;
}

function scores(stats, previous) {
  const row = element("dl", "scores");
  for (const [label, stat] of Object.entries(stats)) {
    const column = element("div", "score");
    const value = element("dd", "hand");
    if (previous?.[label] != null) {
      value.append(element("del", "old", previous[label]));
    }
    value.append(element("span", "current", stat.current));
    column.append(element("dt", "label", label), value);
    row.append(column);
  }
  return row;
}

function entries(title, current, obsolete = [], drawing) {
  const group = element("section", "entries");
  group.append(element("h3", "label", title));
  const lines = element("ul", "lines hand");
  for (const note of obsolete) {
    const line = element("li", "line");
    line.append(element("del", "old", note));
    lines.append(line);
  }
  for (const text of current) {
    const line = element("li", "line");
    line.append(element("span", "entry", text));
    lines.append(line);
  }
  group.append(lines);
  if (drawing) group.append(art(drawing, "drawing"));
  return group;
}

export function renderSheet(character, visualHistory = {}) {
  const page = element("aside", "page sheet");
  const ink = element("div", "ink");
  ink.append(
    element("h2", "title", "Adventure Sheet"),
    element("div", "divider flourish"),
  );
  if (character === null) {
    ink.append(element("div", "lines blank"));
  } else {
    ink.append(
      scores(character.stats, visualHistory.previous),
      element("div", "divider"),
      entries("Equipment", character.equipment, [], visualHistory.equipmentArt),
      entries("Notes", character.notes, visualHistory.obsoleteNotes),
    );
  }
  page.append(ink, element("div", "curl"));
  return page;
}

export function renderSpread(view, visualHistory, onChoice) {
  const spread = element("div", "spread");
  spread.append(view ? renderNarrative(view, onChoice) : element("article", "page narrative"),
                renderSheet(view?.character ?? null, visualHistory));
  return spread;
}
