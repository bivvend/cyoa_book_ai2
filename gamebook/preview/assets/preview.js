document.title = "The Brass Key at Wyrm’s Tooth — Book preview";

const character = {
  stats: {
    SKILL: { current: 9, initial: 9 },
    ENDURANCE: { current: 12, initial: 16 },
    FORTUNE: { current: 8, initial: 9 },
  },
  equipment: ["Woollen cloak", "Brass key", "3 silver crowns", "8 copper pennies",
              "2 days’ rations", "Lantern", "Length of rope"],
  notes: [
    "Three bells mean danger.",
    "The old shaft is flooded.",
    "Mara keeps a spare lantern in the kitchen.",
    "The brass key fits the gate below the mill.",
    "Watch changes at midnight.",
    "There is a dry path behind the waterfall.",
    "The ferryman waits at dawn.",
  ],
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

export function read() {
  return views[17];
}

export function select(id) {
  return views[destinations[id]];
}
