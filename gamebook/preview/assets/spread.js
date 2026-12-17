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
  image.src = new URL(encodeURIComponent(filename), import.meta.url);
  return image;
}

export function renderNarrative(view, onChoice) {
  const page = element("article", "page narrative");
  const ink = element("div", "ink");
  const heading = element("h1", "section", view.section);
  heading.tabIndex = -1;
  ink.append(heading);
  if (view.illustration) {
    const illustration = art(view.illustration, "illustration");
    illustration.addEventListener("load", () => {
      // Feather rectangular artwork that lacks the wide print’s own faded edges.
      if (illustration.naturalWidth < 1.8 * illustration.naturalHeight) {
        illustration.classList.add("vignette");
      }
    });
    ink.append(illustration);
  }
  for (const text of view.paragraphs) ink.append(element("p", "prose", text));
  const choices = element("div", "choices");
  for (const choice of view.choices) {
    const button = element("button", "choice", choice.text);
    button.type = "button";
    button.addEventListener("click", () => onChoice(choice.id));
    choices.append(button);
  }
  ink.append(choices);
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
    scores(character.stats, visualHistory.previous),
    element("div", "divider"),
    entries("Equipment", character.equipment, [], visualHistory.equipmentArt),
    entries("Notes", character.notes, visualHistory.obsoleteNotes),
  );
  page.append(ink, element("div", "curl"));
  return page;
}

export function renderSpread(view, visualHistory, onChoice) {
  const spread = element("div", "spread");
  spread.append(renderNarrative(view, onChoice), renderSheet(view.character, visualHistory));
  return spread;
}
