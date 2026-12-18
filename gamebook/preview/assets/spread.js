import { renderItems, control } from "./character.js";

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
  page.append(ink);
  updateChoices(page, view, onChoice, plain);
  return page;
}

export function updateChoices(page, view, onChoice, plain = false) {
  const ink = page.querySelector(".ink");
  const number = ink.querySelector("h1").textContent;
  const offset = ink.scrollTop;
  ink.querySelectorAll(".choices, .outcome").forEach(node => node.remove());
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
  if (view.pending) ink.append(element("p", "prose outcome", "The current manuscript ends here."));
  if (!view.ended && !view.choices.length) {
    ink.append(element("p", "prose outcome", `No actions available in section ${number}.`));
  }
  if (choices.childElementCount) ink.append(choices);
  ink.scrollTop = offset;
}

function scores(stats, actions = []) {
  const row = element("dl", "scores");
  for (const [name, stat] of Object.entries(stats)) {
    const column = element("div", "score");
    const value = element("dd", "hand");
    const reduce = actions.find(a => a.action === "reduce" && a.label === name);
    if (reduce) {
      const button = control(reduce.id, "Reduce " + name, "score-action");
      button.textContent = stat.current;
      value.append(button);
    } else value.textContent = stat.current ?? "";
    if (stat.initial != null) value.append(element("small", "", `Initial ${stat.initial}`));
    column.append(element("dt", "label", name), value);
    row.append(column);
  }
  return row;
}

function list(name) {
  const lines = element("ul", "lines hand " + name.toLowerCase());
  lines.setAttribute("aria-label", name);
  lines.tabIndex = 0;
  return lines;
}

function fill(lines, entries) {
  if (lines.childElementCount === entries.length &&
      entries.every((text, i) => lines.children[i].textContent === text)) return;

  // The view has ordered strings, not stable entry IDs. Restore the pixel
  // offset after a change; native scrolling clamps it if the list shrank.
  const offset = lines.scrollTop;
  lines.replaceChildren(...entries.map(text => element("li", "entry", text)));
  lines.scrollTop = offset;
}

export function updateSheet(sheet, character) {
  const { stats, equipment, notes, actions, items } = character;
  sheet.querySelector(".scores").replaceWith(scores(stats, actions));
  const list = sheet.querySelector(".equipment");
  if (items) renderItems(list, character);
  else fill(list, equipment);
  fill(sheet.querySelector(".notes"), notes);
}

function renderSheet() {
  const page = element("aside", "page sheet");
  const ink = element("div", "ink");
  const bar = element("div", "tabs");
  bar.setAttribute("role", "tablist");
  bar.setAttribute("aria-label", "Adventure Sheet");
  const panels = element("div", "panels");

  function select(active) {
    for (const tab of bar.children) {
      const selected = tab === active;
      tab.tabIndex = selected ? 0 : -1;
      tab.setAttribute("aria-selected", String(selected));
      panels.querySelector("#" + tab.getAttribute("aria-controls")).inert = !selected;
    }
  }

  for (const name of ["Character", "Notes"]) {
    const tab = element("button", "tab", name);
    const panel = element("div", "panel");
    tab.type = "button";
    tab.id = "tab-" + name;
    panel.id = "panel-" + name;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panel.id);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    if (name === "Character") {
      panel.append(scores({}), element("h3", "", "Equipment"), list("Equipment"));
    } else {
      panel.append(list("Notes"));
    }
    tab.addEventListener("click", () => select(tab));
    tab.addEventListener("keydown", event => {
      let target;
      switch (event.key) {
        case "Home": target = bar.firstElementChild; break;
        case "End": target = bar.lastElementChild; break;
        case "ArrowLeft": target = tab.previousElementSibling ?? bar.lastElementChild; break;
        case "ArrowRight": target = tab.nextElementSibling ?? bar.firstElementChild; break;
        default: return;
      }
      event.preventDefault();
      select(target);
      target.focus();
    });
    bar.append(tab);
    panels.append(panel);
  }
  select(bar.firstElementChild);
  ink.append(element("h2", "title", "Adventure Sheet"), element("div", "divider flourish"), bar, panels);
  page.append(ink, element("div", "curl"));
  return page;
}

export function renderSpread() {
  const spread = element("div", "spread");
  spread.append(element("article", "page narrative"), renderSheet());
  return spread;
}
