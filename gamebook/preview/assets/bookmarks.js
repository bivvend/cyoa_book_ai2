import { bookmarks, read, submit } from "./live.js";

function node(tag, text, style) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (style) el.className = style;
  return el;
}

function ask(book, action, slot, page) {
  const naming = action === "save";
  const occupied = slot && slot.status !== "empty";
  const name = slot?.name ?? slot?.reason;
  const dialog = node("dialog", null, "sheet-prompt bookmark-prompt");
  dialog.setAttribute("aria-labelledby", "bookmark-heading");
  const form = node("form");
  const verb = { save: occupied ? "Replace" : "Save", load: "Load", erase: "Erase", restart: "Begin again" }[action];
  const heading = node("h2", verb + (name ? " “" + name + "”" : naming ? " bookmark" : "") + "?");
  heading.id = "bookmark-heading";
  form.append(heading);
  const input = node("input");
  if (naming) {
    input.type = "text";
    input.maxLength = 48;
    input.required = true;
    input.value = slot.name ?? "Page " + page;
    input.setAttribute("aria-label", "Bookmark name");
    form.append(input);
  } else if (action !== "erase") {
    form.append(node("p", action === "load" ? "This will replace your current progress." :
      "Your current progress will be lost. Your saved bookmarks will remain available."));
  }
  const accept = node("button", verb);
  const cancel = node("button", "Cancel");
  accept.type = "submit";
  cancel.type = "button";
  const actions = node("div");
  actions.append(accept, cancel);
  form.append(actions);
  dialog.append(form);
  book.append(dialog);
  return new Promise(resolve => {
    function finish(value) {
      dialog.close();
      dialog.remove();
      resolve(value);
    }
    dialog.oncancel = cancel.onclick = event => {
      event.preventDefault();
      finish(null);
    };
    input.oninput = () => { accept.disabled = !input.value.trim(); };
    form.onsubmit = event => {
      event.preventDefault();
      if (!dialog.open || accept.disabled) return;
      finish(naming ? { name: input.value.trim(), replace: occupied } : { confirm: true });
    };
    dialog.showModal();
    if (naming) input.select();
    else cancel.focus();
  });
}

export function bookmarkPage({ book, title, run, loaded, restart, sync }) {
  const page = node("section", null, "page bookmarks");
  const ink = node("div", null, "ink");
  ink.tabIndex = 0;
  ink.setAttribute("aria-label", "Bookmarks");
  ink.setAttribute("role", "region");
  page.append(ink);
  let list, uncertain = false;

  function link(parent, label, callback) {
    const button = node("button", label);
    button.type = "button";
    button.onclick = event => {
      if (event.detail <= 1 && !event.target.closest("[inert]")) callback();
    };
    parent.append(button);
  }

  function render(message = "") {
    const offset = ink.scrollTop;
    ink.replaceChildren(node("h2", "Bookmarks", "title"), node("p", title, "book-name"));
    if (message || list.problem) {
      const notice = node("p", message || list.problem + ". Load a bookmark or begin again.", "warning");
      notice.setAttribute("role", "alert");
      ink.append(notice);
    }
    for (const slot of list.slots) {
      const group = node("section", null, "slot");
      group.append(node("div", null, "divider"), node("h3", "Bookmark " + "I".repeat(slot.slot)));
      group.append(node("p", slot.name ?? slot.reason ?? "Unused", "slot-name"));
      if (slot.status === "occupied") {
        const date = new Date(slot.timestamp).toLocaleString(undefined, {
          day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit",
        });
        group.append(node("p", "Page " + slot.page + "  ·  " + date));
        const stats = Object.entries(slot.stats);
        const important = stats.filter(([key]) => /^(endurance|fortune)$/i.test(key));
        const summary = (important.length ? important : stats.slice(0, 3))
          .map(([key, value]) => key[0] + key.slice(1).toLowerCase() + " " + value);
        if (summary.length) group.append(node("p", summary.join("   ·   ")));
      }
      const actions = node("div", null, "slot-actions");
      if (slot.token) {
        if (list.continuation) link(actions, "Save here", () => change("save", slot));
        if (slot.status === "occupied") link(actions, "Load", () => change("load", slot));
        if (slot.status !== "empty") link(actions, "Erase", () => change("erase", slot));
      }
      group.append(actions);
      ink.append(group);
    }
    ink.append(node("div", null, "divider final-rule"));
    if (list.continuation || list.problem) link(ink, "Begin again", () => change("restart"));
    ink.scrollTop = message ? 0 : offset;
  }

  async function refresh(message = "") {
    try {
      list = await bookmarks();
      const view = await read();
      if (view.revision !== list.revision) throw new Error("Progress changed");
      await sync(view);
      uncertain = false;
      render(message);
    } catch {
      ink.replaceChildren(node("h2", "Bookmarks", "title"), node("p", "Could not refresh progress."));
      link(ink, "Retry", () => run(() => refresh()));
    }
  }

  async function change(action, slot) {
    const fields = await ask(book, action, slot, list.page);
    if (!fields) return;
    await run(async () => {
      try {
        const body = { revision: list.revision, ...fields };
        if (slot) Object.assign(body, { slot: slot.slot, token: slot.token });
        const result = await submit(slot ? "bookmarks/" + action : "restart", body);
        if (action === "restart") return restart();
        if (action === "load") return loaded(result);
        list = result;
        render();
      } catch (error) {
        uncertain = true;
        await refresh(error.message + " Check the refreshed bookmarks before trying again.");
      }
    });
  }
  return { page, refresh, get uncertain() { return uncertain; } };
}
