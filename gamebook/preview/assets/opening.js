import { read, submit, bookmarks } from "./live.js";
import { setupBookmark } from "./rules.js";

// The opening surfaces never submit a story action.
const FLASH_MS = 250;
const SWING_MS = 2400;
const motion = matchMedia("(prefers-reduced-motion: reduce)");

function letter(box, title) {
  const heading = box.querySelector("h1");
  heading.setAttribute("aria-label", title);
  const link = title.match(/^(.{1,24}?) (of the|of|in|at|and|&|from|to|de|du|des|von) (.{1,24})$/iu);
  if (link) {
    for (const part of link.slice(1)) {
      const line = document.createElement("span");
      line.textContent = part;
      if (heading.childNodes.length) heading.append(" ");
      heading.append(line);
    }
  } else {
    heading.textContent = title;
  }

  // Measure the actual face, not a character count. Leave room for swashes.
  function fit() {
    if (!box.clientWidth) return;
    let min = 1, max = box.clientHeight * .62;
    for (let i = 0; i < 10; ++i) {
      const size = (min + max) / 2;
      heading.style.fontSize = size + "px";
      const inkHeight = heading.offsetHeight - 2 * parseFloat(getComputedStyle(heading).paddingTop);
      if (heading.scrollWidth <= heading.clientWidth && inkHeight <= box.clientHeight) min = size;
      else max = size;
    }
    heading.style.fontSize = min + "px";
  }
  fit();
  return fit;
}

async function lift(book, board, shade) {
  if (motion.matches || document.hidden) return;
  const events = new AbortController();
  let frame, deadline;
  try {
    await new Promise(resolve => {
      const options = { signal: events.signal };
      window.addEventListener("resize", resolve, options);
      document.addEventListener("visibilitychange", resolve, options);
      motion.addEventListener("change", resolve, options);
      deadline = setTimeout(resolve, SWING_MS * 2);
      const start = performance.now();
      function paint(now) {
        const t = Math.max(0, (now - start - FLASH_MS * .6) / SWING_MS);
        if (t >= 1) return resolve();
        const progress = .5 - .5 * Math.cos(t * Math.PI);
        const angle = Math.PI * progress;
        const height = Math.sin(angle);
        // Pull back just enough to clear the near edge at full lift.
        book.style.transform = `translateX(${25 * (progress - 1)}%) scale(${1 - .078 * height})`;
        board.style.transform = `perspective(650cqw) rotateY(${-angle}rad)`;
        shade.style.opacity = 1 - progress;
        shade.style.transform = `scaleX(${Math.max(0, Math.cos(angle)) + .35 * height})`;
        shade.style.filter = `blur(${.3 + 2 * height}cqw)`;
        frame = requestAnimationFrame(paint);
      }
      frame = requestAnimationFrame(paint);
    });
  } finally {
    events.abort();
    clearTimeout(deadline);
    cancelAnimationFrame(frame);
    book.style.removeProperty("transform");
    board.style.removeProperty("transform");
    shade.remove();
  }
}

export async function openBook(spread, reader) {
  const book = spread.closest(".book");
  const info = JSON.parse(book.dataset.cover);
  const marker = info.session && info.adventure && JSON.stringify([info.adventure, info.session]);
  const key = "gamebook.reader";
  document.title = info.title;
  spread.inert = true;

  let resume = false;
  try { resume = info.progress && marker && sessionStorage.getItem(key) === marker; } catch { /* Storage is optional. */ }
  const surfaces = document.querySelector("#opening").content.cloneNode(true);
  const board = surfaces.querySelector(".board");
  const shade = surfaces.querySelector(".cover-shadow");
  const ruby = board.querySelector(".ruby");
  const leaf = surfaces.querySelector(".title-leaf");
  const begin = leaf.querySelector(".begin");
  const game = book.querySelector(".game-ribbon");
  const ribbons = book.querySelectorAll(".bookmark,.game-ribbon");
  function lock(value) {
    for (const button of ribbons) button.disabled = value;
  }
  // A held Enter key must not activate the newly focused title action.
  begin.addEventListener("keydown", event => {
    if (event.repeat) event.preventDefault();
  });
  const lastWord = info.title.split(/\s+/).at(-1);
  const initial = (lastWord.match(/[\p{L}\p{N}]/u)?.[0] || "✧").toUpperCase();
  for (const seal of surfaces.querySelectorAll(".stamp,.rosette")) seal.textContent = initial;
  // Keep each fallback in place unless its own artwork loads successfully.
  for (const [selector, src] of [[".stamp", info.emblem], [".frame", info.endpaper]]) {
    if (!src || (resume && selector === ".stamp")) continue;
    const mount = board.querySelector(selector);
    const image = new Image();
    image.alt = "";
    image.onload = () => {
      mount.style.setProperty("--art-ratio", image.naturalWidth / image.naturalHeight);
      mount.replaceChildren(image);
    };
    image.src = src;
  }
  ruby.setAttribute("aria-label", "Open " + info.title);
  function label(progress, problem) {
    info.progress = progress;
    info.problem = problem;
    begin.textContent = (progress ? "Continue" : "Begin") + " the adventure";
    leaf.querySelector(".load-error").textContent = problem ? problem + ". Open Game to load or begin again." : "";
  }
  label(info.progress, info.problem);
  leaf.querySelector(".teaser").textContent = info.teaser || "";

  // Keep the leaf outside the inert live spread; the renderer copies it into the turn.
  leaf.inert = true;
  book.insertBefore(surfaces, game);
  const fits = [...book.querySelectorAll(".lettering")].map(box => letter(box, info.title));
  const fit = () => fits.forEach(measure => measure());
  const observer = new ResizeObserver(fit);
  observer.observe(book);
  document.fonts.ready.then(fit);
  document.fonts.addEventListener("loadingdone", fit);

  function putAwayTitle() {
    observer.disconnect();
    document.fonts.removeEventListener("loadingdone", fit);
    board.remove();
    shade.remove();
    leaf.remove();
  }

  function restoreTitle() {
    game.before(board, leaf);
    observer.observe(book);
    document.fonts.addEventListener("loadingdone", fit);
    fit();
  }

  function titlePage() {
    lock(false);
    book.dataset.phase = "title";
    board.inert = true;
    shade.remove();
    leaf.inert = false;
    begin.focus({ preventScroll: true });
  }

  ruby.addEventListener("click", async event => {
    if (event.detail > 1 || book.dataset.phase !== "closed") return;
    book.dataset.phase = "opening";
    board.inert = true;
    try {
      await lift(book, board, shade);
    } finally {
      titlePage();
    }
  });

  function reading() {
    putAwayTitle();
    label(true);
    lock(false);
    book.dataset.phase = "reading";
    spread.inert = false;
    spread.querySelector("h1").focus({ preventScroll: true });
    try { if (marker) sessionStorage.setItem(key, marker); } catch { /* Private browsing. */ }
  }

  function reset() {
    reader.clear();
    label(false);
    try { sessionStorage.removeItem(key); } catch { /* Private browsing. */ }
  }

  let uncertain = false;
  async function enter(skip) {
    if (info.problem) return game.click();
    lock(true);
    book.dataset.phase = skip ? "resuming" : "turning";
    leaf.inert = true;
    leaf.querySelector(".load-error").textContent = "";
    try {
      if (uncertain) await bookmarks();
      let view = await read();
      uncertain = false;
      if (view.started === false) {
        if (view.problem || skip || info.progress) {
          label(false, view.problem);
          return titlePage();
        }
        try {
          view = await submit("begin", { revision: view.revision });
        } catch (error) {
          uncertain = true;
          await bookmarks();
          view = await read();
          uncertain = false;
          if (view.started === false) throw error;
        }
      }
      await reader.display(view, !skip, skip ? null : leaf);
      reading();
    } catch (error) {
      titlePage();
      begin.textContent = "Retry";
      leaf.querySelector(".load-error").textContent = error.message;
    }
  }
  begin.addEventListener("click", event => {
    if (event.detail <= 1 && book.dataset.phase === "title") enter(false);
  });
  setupBookmark({ book, spread, game, leaf, lock, putAwayTitle, restoreTitle, titlePage,
                  reader, reading, reset, label, title: info.title });
  if (resume) await enter(true);
}
