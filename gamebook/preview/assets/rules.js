import { readSheet } from "./live.js";
import { updateSheet } from "./spread.js";
import { turnPage } from "./turn.js";
import { bookmarkPage } from "./bookmarks.js";

function rulePage(book) {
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
  return rules;
}

// Both ribbons share a single origin. The original narrative and sheet stay mounted.
export function setupBookmark({ book, spread, game, leaf, lock, putAwayTitle, restoreTitle, titlePage,
                                reader, reading, reset, label, title }) {
  const sheet = spread.querySelector(".sheet");
  const bookmark = book.querySelector(".bookmark");
  const rules = bookmark && rulePage(book);
  let position, active, busy = false;

  async function run(operation) {
    if (busy) return;
    busy = true;
    lock(true);
    spread.inert = true;
    try {
      await operation();
    } finally {
      busy = false;
      lock(menu.uncertain);
      spread.inert = book.dataset.phase === "title";
      active?.querySelector(".ink").focus({ preventScroll: true });
    }
  }

  function select(page) {
    active?.remove();
    active = page;
    game.textContent = page === menu.page ? "Return" : "Game";
    if (bookmark) bookmark.textContent = page === rules ? "Return" : "Rules";
  }

  function restorePosition() {
    position.tab.click();
    for (const [list, offset] of position.lists) list.scrollTop = offset;
    for (const button of sheet.querySelectorAll("[data-control]")) button.disabled = false;
  }

  async function turn(front, reverse, backward = false) {
    try {
      await turnPage(front, reverse, backward);
    } catch (error) {
      console.warn("Showing the requested spread without a turn.", error);
    }
  }

  async function back(toTitle, restarting = false) {
    if (toTitle) {
      book.dataset.phase = "returning";
      restoreTitle();
    } else {
      book.dataset.phase = "reading";
    }
    await turn(toTitle ? leaf : sheet, active, true);
    select(null);
    restorePosition();
    if (restarting) reset();
    if (toTitle) titlePage();
    else {
      spread.inert = false;
      game.disabled = false;
      game.focus({ preventScroll: true });
    }
  }

  function readOnly() {
    for (const button of sheet.querySelectorAll("[data-control]")) button.disabled = true;
  }

  const menu = bookmarkPage({
    book, title, run,
    async sync(view) {
      const started = view.started !== false;
      if (!started) {
        position.title = true;
        reset();
        const stats = Object.fromEntries(Object.keys(view.character.stats).map(key => [key, {}]));
        updateSheet(sheet, { stats, equipment: [], notes: [] });
      } else if (reader.current()?.revision !== view.revision) {
        await reader.display(view, false);
      }
      label(started, view.problem);
      readOnly();
    },
    async loaded(view) {
      await reader.display(view, true);
      select(null);
      reading();
    },
    restart: () => back(true, true),
  });

  async function show(page) {
    const fromTitle = book.dataset.phase === "title";
    if (!active) {
      position = {
        title: fromTitle, tab: sheet.querySelector('[aria-selected="true"]'),
        lists: [...sheet.querySelectorAll(".lines")].map(list => [list, list.scrollTop]),
      };
    }
    if (fromTitle) {
      leaf.inert = true;
      book.dataset.phase = "turning";
    }
    if (page === menu.page) await menu.refresh();
    else if (fromTitle || active === menu.page) {
      try {
        updateSheet(sheet, await readSheet());
      } catch (error) {
        console.warn("Could not refresh the Adventure Sheet.", error);
      }
    }
    readOnly();
    await turn(fromTitle ? leaf : sheet, page);
    if (fromTitle) putAwayTitle();
    select(page);
    book.dataset.phase = page === rules ? "rules" : "game";
    spread.append(page);
    for (const table of page.querySelectorAll("table")) table.scrollLeft = 0;
    page.querySelector(".ink").scrollTop = 0;
  }

  for (const [button, page] of [[game, menu.page], [bookmark, rules]]) {
    button?.addEventListener("click", event => {
      if (event.detail > 1 || button.disabled || !["title", "reading", "rules", "game"].includes(book.dataset.phase)) return;
      run(() => active === page ? back(page === rules || position.title) : show(page));
    });
  }
}
