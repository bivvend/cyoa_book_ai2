import { readSheet } from "./live.js";
import { updateSheet } from "./spread.js";
import { turnPage } from "./turn.js";

// Rules is a reading surface, not a passage. Keep the original passage and
// the two sheet scrollports mounted throughout the visit.
export function setupBookmark({ book, spread, bookmark, leaf, putAwayTitle, restoreTitle, titlePage }) {
  const sheet = spread.querySelector(".sheet");
  const rules = document.createElement("section");
  rules.className = "page rules";
  const text = document.createElement("div");
  text.className = "ink";
  text.tabIndex = 0;
  text.setAttribute("role", "region");
  text.setAttribute("aria-label", "Rules");
  text.append(book.querySelector("#rules").content);
  for (const table of text.querySelectorAll("table")) table.tabIndex = 0;
  rules.append(text);
  let position;

  async function turn(front, backward = false) {
    try {
      await turnPage(front, rules, backward);
    } catch (error) {
      console.warn("Showing the requested spread without a turn.", error);
    }
  }

  async function showRules(fromTitle) {
    if (fromTitle) {
      leaf.inert = true;
      book.dataset.phase = "turning";
      try {
        updateSheet(sheet, await readSheet());
      } catch (error) {
        console.warn("Could not refresh the Adventure Sheet.", error);
      }
    }
    position = {
      tab: sheet.querySelector('[aria-selected="true"]'),
      lists: [...sheet.querySelectorAll(".lines")].map(list => [list, list.scrollTop]),
    };
    for (const button of sheet.querySelectorAll("[data-control]")) button.disabled = true;
    await turn(fromTitle ? leaf : sheet);
    if (fromTitle) putAwayTitle();
    book.dataset.phase = "rules";
    spread.append(rules);
    text.scrollTop = 0;
    spread.inert = false;
    bookmark.textContent = "Return";
    text.focus({ preventScroll: true });
  }

  async function backToTitle() {
    book.dataset.phase = "returning";
    restoreTitle();
    await turn(leaf, true);
    rules.remove();
    position.tab.click();
    for (const [list, offset] of position.lists) list.scrollTop = offset;
    for (const table of rules.querySelectorAll("table")) table.scrollLeft = 0;
    bookmark.textContent = "Rules";
    titlePage();
  }

  bookmark.addEventListener("click", async event => {
    const phase = book.dataset.phase;
    if (event.detail > 1 || bookmark.disabled || !["title", "reading", "rules"].includes(phase)) return;
    bookmark.disabled = true;
    spread.inert = true;
    try {
      if (phase === "rules") await backToTitle();
      else await showRules(phase === "title");
    } finally {
      bookmark.disabled = false;
    }
  });
}
