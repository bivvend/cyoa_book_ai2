// A rolling fold: the distance along the paper is not the distance on screen.
// Approximate the curved part of the reverse with three narrow tangent bands.
// The rest is one undistorted surface. No markup or measurements per frame.
const TURN_MS = 720;
const HALF_PI = Math.PI / 2;
const arcs = [0, .48, .98, HALF_PI];

function paint({ front, back, roll, shadow, width }, t) {
  const progress = t * t * (3 - 2 * t);
  const angle = .79 * (1 - t) ** 3.45;
  const c = Math.cos(angle), s = Math.sin(angle);
  const depth = width * (.081 + .919 * progress);
  const radius = Math.min(.46 * depth, .48 * (width - depth), .198 * width);
  const edge = depth + (HALF_PI - 1) * radius;
  const strength = Math.sin(Math.PI * t);

  // The fold is oblique: measure along its normal from the upper outer corner.
  // Reflect the clipping coordinates for the sheet, never the printed reverse.
  const rotate = `rotate(${-angle}rad)`;
  function band(page, start, end, scale, offset, isFront) {
    function point(distance, along) {
      const x = distance * c - along * s;
      const y = distance * s + along * c;
      return `${isFront ? width - x : x}px ${y}px`;
    }
    const span = width * 2;
    page.style.clipPath = `polygon(${point(start, -span)},${point(end, -span)},${point(end, span)},${point(start, span)})`;
    page.style.transform = `translateX(${width}px) ${rotate} translateX(${-offset}px) scaleX(${scale}) ` +
      (isFront ? `rotate(${angle}rad) translateX(-100%)` : rotate);
  }

  // A half-cylinder, approximated with tangent bands. Overlap by a screen
  // pixel at internal joins to keep antialiasing from exposing seams.
  for (let i = 0; i < arcs.length - 1; ++i) {
    const a = arcs[i], b = arcs[i + 1];
    const scale = (Math.cos(a) - Math.cos(b)) / (b - a);
    const projected = edge + radius * (1 - Math.cos(a));
    const overlap = i ? 1.4 / scale : 0;
    band(back[i], depth - b * radius, depth - a * radius + overlap, scale,
      projected + scale * (depth - a * radius), false);
    band(front[i], depth + a * radius - overlap, depth + b * radius, scale,
      projected - scale * (depth + a * radius), true);
  }
  band(back.at(-1), -width, depth - HALF_PI * radius + 1.5, 1, 2 * depth, false);
  // Only the title leaf differs from the sheet revealed behind it.
  if (front.length === arcs.length) {
    band(front.at(-1), depth + HALF_PI * radius - 1.5, width * 2, 1, 0, true);
  }
  roll.style.setProperty("--light", `linear-gradient(${90 + angle * 180 / Math.PI}deg,
      transparent ${depth - 2.4 * radius}px, #5a301219 ${depth - 1.5 * radius}px,
      #fff9df72 ${depth - .75 * radius}px, #592d1280 ${depth}px)`);
  const blur = (.007 + .023 * strength) * width;
  band(shadow, -width, 2 * depth - edge, 1, 2 * depth, false);
  shadow.style.boxShadow = `${-.026 * strength * width}px ${.013 * strength * width}px
      ${2 * blur}px rgb(42 19 4 / ${.54 * (1 - t ** 5)})`;
  // The portion still touching the desk is the original sheet; shade only
  // the thin strip just uncovered to the right of the bend.
  roll.parentElement.style.setProperty("--shade", `linear-gradient(${270 - angle * 180 / Math.PI}deg,
      transparent ${edge - 3 * blur}px, rgb(53 23 6 / ${.23 * strength}) ${edge}px,
      transparent ${edge + blur}px)`);
}

// Operate on prepared DOM, never on game data. Resolution always means land now.
// Playing the same fold backwards returns the paper to the title without mirroring its ink.
export async function turnPage(sheet, reverse, backward = false) {
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  if (motion.matches || document.hidden) return;

  const width = sheet.getBoundingClientRect().width;
  const layer = document.createElement("div");
  layer.className = "turn";
  layer.inert = true;
  layer.setAttribute("aria-hidden", "true");
  const front = arcs.slice(sheet.classList.contains("title-leaf") ? 0 : 1).map(() => {
    const copy = sheet.cloneNode(true);
    copy.querySelector(".curl")?.remove();
    for (const node of copy.querySelectorAll("[id]")) {
      node.removeAttribute("id");
      node.removeAttribute("aria-controls");
      node.removeAttribute("aria-labelledby");
    }
    return copy;
  });
  const roll = document.createElement("div");
  roll.className = "roll";
  const back = arcs.map(() => reverse.cloneNode(true));
  roll.append(...back);
  const shadow = document.createElement("div");
  shadow.className = "page shadow";
  layer.append(...front, shadow, roll);

  const leaf = { front, back, roll, shadow, width };
  const events = new AbortController();
  let frame, deadline;
  try {
    sheet.parentElement.append(layer);
    // cloneNode copies the tab selection but not the native scroll positions.
    // Set these only once the copies have layout, before the first paint.
    const offsets = [...sheet.querySelectorAll(".lines")].map(list => list.scrollTop);
    for (const copy of front) {
      copy.querySelectorAll(".lines").forEach((list, i) => { list.scrollTop = offsets[i]; });
    }
    // A reverse turn starts on the reader's actual line, not at the top.
    const ink = reverse.querySelector(".ink");
    if (ink?.scrollTop) {
      for (const copy of back) copy.querySelector(".ink").scrollTop = ink.scrollTop;
    }
    await new Promise((resolve, reject) => {
      const options = { signal: events.signal };
      window.addEventListener("resize", resolve, options);
      document.addEventListener("visibilitychange", resolve, options);
      motion.addEventListener("change", resolve, options);
      // Also unlock if the browser suspends animation frames without hiding.
      deadline = setTimeout(resolve, 3 * TURN_MS);
      let start;
      function tick(now) {
        try {
          start ??= now;
          const t = (now - start) / TURN_MS;
          if (t >= 1) return resolve();
          paint(leaf, backward ? 1 - t : t);
          frame = requestAnimationFrame(tick);
        } catch (error) {
          reject(error);
        }
      }
      // Let the initial composite paint before starting the elapsed-time clock.
      paint(leaf, backward ? 1 : 0);
      frame = requestAnimationFrame(() => {
        frame = requestAnimationFrame(tick);
      });
    });
  } finally {
    clearTimeout(deadline);
    cancelAnimationFrame(frame);
    events.abort();
    layer.remove();
  }
}
