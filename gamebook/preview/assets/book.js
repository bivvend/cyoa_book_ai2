import { renderNarrative, renderSheet, renderSpread } from "./spread.js";
import { turnPage } from "./turn.js";

const live = location.pathname === "/play";
const source = live ? await import("./live.js") : await import("./preview.js");
const spread = renderSpread(null, null, choose);
spread.classList.toggle("live", live);
document.querySelector(".pages").replaceChildren(spread);
let current = null;

async function ready(narrative, sheet) {
  const images = [...narrative.querySelectorAll("img"), ...(sheet?.querySelectorAll("img") ?? [])];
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

async function display(next, animate) {
  const previous = spread.querySelector(".sheet");
  let narrative, sheet;
  try {
    narrative = renderNarrative(next, choose);
    if (!live && next.character !== current?.character) {
      sheet = renderSheet(next.character, source.visualHistory);
    }
    if (animate) {
      await ready(narrative, sheet);
      await turnPage(previous, narrative);
    }
  } catch (error) {
    // A successful move is already committed on the server. Land it even if
    // its artwork or the animation failed; never send another choice here.
    console.warn("Displaying the passage without a turn.", error);
    if (!narrative) narrative = renderNarrative(next, choose, { plain: true });
    const image = narrative.querySelector("img");
    if (image && !image.naturalWidth) image.remove();
  }

  spread.querySelector(".narrative").replaceWith(narrative);
  // The sheet changes only at landing. Future handwriting belongs here.
  if (sheet) previous.replaceWith(sheet);
  current = next;
}

function offline() {
  const page = spread.querySelector(".narrative");
  for (const button of page.querySelectorAll(".choice")) button.disabled = true;
  if (page.querySelector(".failure")) return;
  const notice = document.createElement("div");
  notice.className = "failure";
  notice.setAttribute("role", "alert");
  const retry = document.createElement("button");
  retry.type = "button";
  retry.textContent = "Retry";
  retry.addEventListener("click", () => update());
  notice.append("Cannot reach the game. ", retry);
  page.append(notice);
}

function choose(id) {
  if (!current?.choices.some(choice => choice.id === id) || spread.querySelector(".failure")) return;
  return update(id);
}

// A read is also the recovery path after rejection, conflict or a lost reply.
async function update(id) {
  if (spread.inert) return;
  spread.inert = true;
  try {
    let next;
    if (id !== undefined) {
      try {
        next = await source.select(id, current.revision);
      } catch {
        // The server may already have advanced. Reconcile without a turn.
      }
    }
    if (next) await display(next, true);
    else await display(await source.read(), false);
  } catch {
    offline();
  } finally {
    spread.inert = false;
    const focus = spread.querySelector(".failure button") ?? spread.querySelector("h1");
    focus?.focus({ preventScroll: true });
  }
}

update();
