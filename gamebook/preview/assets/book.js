import { bindCharacter } from "./character.js";
import { renderNarrative, renderSpread, updateSheet, updateChoices } from "./spread.js";
import { turnPage } from "./turn.js";

const live = location.pathname === "/play";
const source = live ? await import("./live.js") : await import("./preview.js");
const spread = renderSpread();
spread.classList.toggle("live", live);
document.querySelector(".pages").replaceChildren(spread);
let current = null;

async function ready(narrative) {
  const images = [...narrative.querySelectorAll("img")];
  let timeout;
  try {
    const decoded = images.map(image => image.decode().catch(() => image.remove()));
    await Promise.race([
      Promise.all([document.fonts.ready, ...decoded]),
      new Promise((_, reject) => {
        timeout = setTimeout(() => reject(new Error("Page assets timed out")), 5000);
      }),
    ]);
  } finally {
    clearTimeout(timeout);
  }
}

async function display(next, animate, titleLeaf) {
  const previous = spread.querySelector(".sheet");
  // Only the title turn uncovers a different sheet. Populate it before any frame.
  if (titleLeaf) updateSheet(previous, next.character);
  // Continue can reuse the mounted passage, including its exact reading position.
  const prior = spread.querySelector(".narrative");
  const same = titleLeaf && current && current.revision === next.revision &&
    current.section === next.section && !prior.querySelector(".failure");
  let narrative;
  try {
    narrative = same ? prior : renderNarrative(next, choose);
    if (animate) {
      await ready(narrative);
      await turnPage(titleLeaf ?? previous, narrative);
    }
  } catch (error) {
    // A successful move is already committed on the server. Land it even if
    // its artwork or the animation failed; never send another choice here.
    console.warn("Displaying the passage without a turn.", error);
    if (!narrative) narrative = renderNarrative(next, choose, { plain: true });
    const image = narrative.querySelector("img");
    if (image && !image.naturalWidth) image.remove();
  }

  if (prior !== narrative) prior.replaceWith(narrative);
  // Keep the old sheet mounted through the last frame, including its tab and scrollports.
  if (!titleLeaf && next.character !== current?.character) updateSheet(previous, next.character);
  current = next;
}

function offline(message = "Cannot reach the game.") {
  const page = spread.querySelector(".narrative");
  for (const button of spread.querySelectorAll(".choice, [data-control]")) button.disabled = true;
  if (page.querySelector(".failure")) return;
  const notice = document.createElement("div");
  notice.className = "failure";
  notice.setAttribute("role", "alert");
  const retry = document.createElement("button");
  retry.type = "button";
  retry.textContent = "Retry";
  retry.addEventListener("click", () => update());
  notice.append(message + " ", retry);
  page.append(notice);
}

function choose(id) {
  if (!current?.choices.some(choice => choice.id === id) || spread.querySelector(".failure")) return;
  return update(id);
}

// A read is also the recovery path after rejection, conflict or a lost reply.
async function update(id, command) {
  if (spread.inert) return;
  spread.inert = true;
  const ribbons = document.querySelectorAll(".bookmark,.game-ribbon");
  for (const button of ribbons) button.disabled = true;
  try {
    let next, applied = false;
    if (command || id !== undefined) {
      try {
        next = command ? await source.act(command, current.revision) : await source.select(id, current.revision);
        applied = true;
      } catch (error) {
        // A lost reply may represent a committed move. Refresh both resources.
        [, next] = await Promise.all([source.bookmarks(), source.read()]);
        if (next.revision === current.revision && (error.status >= 500 || error.status === 409)) {
          offline(error.message);
          return;
        }
      }
    }
    if (!next && live && spread.querySelector(".failure")) await source.bookmarks();
    next ??= await source.read();
    if (next.started === false) return location.reload();
    if (command && applied && next.section === current.section) {
      updateChoices(spread.querySelector(".narrative"), next, choose);
      updateSheet(spread.querySelector(".sheet"), next.character);
      current = next;
    } else await display(next, applied && !command);
  } catch {
    offline();
  } finally {
    spread.inert = false;
    for (const button of ribbons) button.disabled = false;
    const focus = spread.querySelector(".failure button") ?? (command ? null : spread.querySelector("h1"));
    focus?.focus({ preventScroll: true });
  }
}

if (live) {
  bindCharacter(spread, () => current, command => update(undefined, command));
  const { openBook } = await import("./opening.js");
  openBook(spread, {
    display, current: () => current,
    clear() {
      current = null;
      spread.querySelector(".narrative").replaceChildren();
      spread.querySelector(".tab").click();
      for (const list of spread.querySelectorAll(".lines")) list.scrollTop = 0;
    },
  });
} else {
  update();
}
