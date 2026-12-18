"""Offline author responses for a fresh CLI build. Never write generated outputs here."""
import json
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ai import Reply

EMPTY = dict(situation="Arrive alone.", stats=[], equipment=[], quantities=[], notes=[], private=[])
OPENING = dict(EMPTY, situation="The bell keeper arrives at the quay with a waxed cord, six sun chips and three tide beads.",
               stats=[dict(id="resonance", label="Resonance", initial="1d6+2", minimum=0, maximum="initial")],
               equipment=[dict(id="cord", label="Waxed cord")],
               quantities=[dict(id="chips", label="Sun chips", amount=6),
                           dict(id="beads", label="Tide beads", amount=3)])

STORY = """## S01_start
The clouds are coming loose. One has caught on a chimney and is unravelling, thread by silver thread, into the fish market.

You wind your waxed cord round your wrist. On the stall beside the belfry steps a glass striker lies in a nest of salt. The sign says TWO SUN CHIPS.

- Buy the glass striker for two sun chips and climb the steps. -> S01_loft
- Walk past the stall and climb the steps. -> S01_loft

## S01_loft
The bell hangs mouth upwards. It holds a spoonful of sky. An inscription runs round the rim, almost lost under the green of the bronze.

- If you have the glass striker, sound the bell with it. -> S01_ring
- Rub the green from the inscription. -> S01_rim
- Go back to the market. -> S01_start
- Lash the loose cloud to the weather vane with your cord. -> S01_tie

## S01_rim
You trace the letters with a cold thumb. “The bell calls the rain by its childhood name.”

- Step back from the rim. -> S01_loft

## S01_ring
The glass sings against the bronze. Every washing line in the harbour bows under the sudden weight of clean rain.

**The End**

## S01_tie
The knot holds. All morning a small white cloud turns patiently above the roofs, showing the fishermen the wind.

**The End**
"""


class Replay:
    def __init__(self, *, empty=False):
        self.empty = empty
        self.calls = []

    def generate(self, model, instructions, prompt, *, structured, on_poll=None):
        self.calls.append((instructions, prompt))
        if structured == "outline":
            answer = dict(opening=EMPTY if self.empty else OPENING, scenes=[
                dict(id="S01", title="Dawn", description="Decide what to do at dawn.")])
        elif structured == "memory":
            answer = {"entries": []}
        elif instructions.startswith("Develop"):
            answer = "A solitary walk." if self.empty else "A keeper can ring the weather bell or tether a cloud."
        elif instructions.startswith("Write this scene"):
            assert "opening" in prompt
            answer = "## S01_start\nYou watch the sunrise.\n**The End**" if self.empty else STORY
        elif instructions.startswith("Compile"):
            payload = json.loads(prompt)
            assert payload["opening"] == (EMPTY if self.empty else OPENING)
            if self.empty:
                answer = {}
            else:
                market, loft = payload["passages"][:2]
                answer = dict(equipment={"striker": "Glass striker"},
                    notes={"inscription": "The bell calls the rain by its childhood name."},
                    entries={"S01_rim": dict(flags={"inscription": True}, once=True)},
                    choices=[
                        dict(choice=market["choices"][0]["id"], once=True, quantities={"chips": {"min": 2}},
                             effect=dict(add={"chips": -2}, flags={"striker": True})),
                        dict(choice=loft["choices"][0]["id"], flags={"striker": True},
                             display="Sound the bell with the glass striker."),
                        dict(choice=loft["choices"][3]["id"], flags={"cord": True},
                             effect=dict(flags={"cord": False}))])
        elif instructions.startswith("Classify inventory"):
            types = {"cord": "none", "chips": "currency", "beads": "currency", "striker": "plot"}
            answer = {k: types[k] for k in json.loads(prompt)}
        elif instructions.startswith("Review the compiled"):
            assert "proposed_state" in json.loads(prompt)
            answer = {"changes": [], "ambiguous": []}
        else:
            answer = "The choices lead to distinct endings."
        return Reply(answer if isinstance(answer, str) else json.dumps(answer))


if __name__ == "__main__":
    import main
    name = "Chimewake-replay"
    destination = ROOT / "adventures" / name
    destination.mkdir(exist_ok=False)
    shutil.copy(ROOT / "adventures/Chimewake/brief.md", destination)
    with patch("ai.Author", Replay), patch("config.OPENAI_MODEL", "offline-replay"), \
            patch.object(sys, "argv", ["main.py", "--adventure", name, "--complete"]):
        main.main()
