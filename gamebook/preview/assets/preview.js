import { renderNarrative, renderSheet, renderSpread } from "./spread.js";
import { turnPage } from "./turn.js";

const character = {
  stats: {
    SKILL: { current: 9, initial: 9 },
    ENDURANCE: { current: 12, initial: 16 },
    FORTUNE: { current: 8, initial: 9 },
  },
  equipment: ["Woollen cloak", "Lantern", "Brass key"],
  notes: ["Three bells mean danger."],
};

// Presentation history is not part of the game view or inferred from initial scores.
const history = {
  previous: { ENDURANCE: 14 },
  obsoleteNotes: ["The old shaft is flooded."],
  equipmentArt: "key.webp",
};

const sample = { character, ended: false, pending: false, illustration: null };
const views = {
  17: {
    ...sample, section: "17", revision: 0, illustration: "village.webp",
    paragraphs: [
      "You reach Wyrm’s Tooth at dusk. Snow has hidden the road behind you. At the inn, a miner presses a brass key into your palm.",
      "Before you can ask what it opens, the mine bell rings.",
    ],
    choices: [
      { id: "17:1", text: "Follow the miner outside" },
      { id: "17:2", text: "Ask the innkeeper about the key" },
    ],
  },
  31: {
    ...sample, section: "31", revision: 1,
    paragraphs: [
      "By the time you pull the door shut, the miner has crossed the square. You follow his prints up the steps to the winding tower.",
      "A second bell sounds. This close, you can feel the iron note in your teeth.",
      "The miner holds up a hand. In the quiet you hear the clink of a chain. Below your feet, someone is drawing the empty cage down into the dark.",
      "“Count the bells,” he whispers. “And whatever you do, don’t give that key to the man who comes up.”",
      "He slips behind the wheelhouse. Light from the inn spills across the snow.",
    ],
    choices: [{ id: "31:1", text: "Hurry back to the inn" }],
  },
  8: {
    ...sample, section: "8", revision: 1, illustration: "inn.webp",
    paragraphs: [
      "The innkeeper turns the key over in her hand. “See that little notch? It’s for the bell tower. My father cut it himself.”",
      "She slides it back across the bar. Outside, the miner is waiting.",
    ],
    choices: [{ id: "8:1", text: "Return to the doorway" }],
    character: { ...character, notes: [...character.notes, "The key opens the bell tower."] },
  },
};

const destinations = { "17:1": 31, "17:2": 8, "31:1": 17, "8:1": 17 };
const pages = document.querySelector(".pages");

let current = views[17];
const spread = renderSpread(current, history, choose);
pages.replaceChildren(spread);

async function prepare(next) {
  const narrative = renderNarrative(next, choose);
  const sheet = next.character === current.character ? null : renderSheet(next.character, history);
  const images = [...narrative.querySelectorAll("img"), ...(sheet?.querySelectorAll("img") ?? [])];
  // Failed art is optional. A stalled load must not lock the book indefinitely.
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
  return { narrative, sheet };
}

async function choose(id) {
  if (spread.inert || !current.choices.some(choice => choice.id === id)) return;
  const next = views[destinations[id]];
  if (!next) return;
  spread.inert = true;
  try {
    const { narrative, sheet } = await prepare(next);
    const previous = spread.querySelector(".sheet");
    try {
      await turnPage(previous, narrative);
    } catch (error) {
      console.warn("Page turn interrupted; settling immediately.", error);
    }
    spread.querySelector(".narrative").replaceWith(narrative);
    // The sheet changes only at landing. Future handwriting belongs here.
    if (sheet) previous.replaceWith(sheet);
    current = next;
  } catch (error) {
    console.warn("Unable to prepare the next page.", error);
  } finally {
    spread.inert = false;
    spread.querySelector("h1").focus({ preventScroll: true });
  }
}
