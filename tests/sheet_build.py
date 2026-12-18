"""Build a temporary book through the normal pipeline; only the author is offline."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

from replay_build import ROOT, EMPTY
from ai import Reply
from gamebook.compiler import compile_book
from gamebook.session import GameSession
from generation import run

GEAR = {"sabre":"Boarding sabre", "axe":"River axe", "coat":"Quilted coat", "cap":"Steel cap"}
STORES = ["Canvas satchel", "Oilskin", "Signal mirror", "Sailcloth", "Pine tar", "Fishing net",
          "Flint", "Tin mug", "Marline spike", "Sounding line", "Compass", "Oar", "Lead weight",
          "Chalk", "Brass whistle", "Waxed thread", "Sea boots", "Gloves", "Lantern", "Wool scarf"]
STORY = """## S01_start
The beacon at Greyhaven has gone out. By the light of the rising moon you can just make out the ribs of a ship on the reef. Beyond it, a single lantern swings from the mast of the last mail boat.

A boy in a sodden green coat sits on the quay. His little dog stands with its paws on your knees, sniffing at your satchel.

“Father took the lighthouse key,” the boy says. “He went up there before the tide turned. He should have come back by now.”

Across the water, three short blasts sound from the mail boat. The pilot is asking for a light.

- Give the boy an oatcake. -> S01_end
- Leave your coat and sabre on the quay. -> S01_end
- Gather supplies from the boathouse. -> S01_stores

## S01_stores
You gather the stores and a second helm.
TEXT

- Climb the lighthouse steps. -> S01_end

## S01_end
You light the beacon in time.
**The End**
""".replace("TEXT", "\n\n".join(STORES + ["The sea is rising."]))


class SheetAuthor:
    def generate(self, model, instructions, prompt, *, structured, on_poll):
        if structured == "outline":
            opening = dict(EMPTY, situation="Reach Greyhaven.",
                stats=[dict(id=k, label=k.upper(), initial=n, minimum=0, maximum="initial")
                       for k,n in [("skill",9), ("endurance",20), ("fortune",11)]],
                equipment=[dict(id=k, label=v) for k,v in GEAR.items()],
                quantities=[dict(id="cakes", label="oatcakes", amount=2), dict(id="coins", label="gold crowns", amount=8)])
            value = dict(opening=opening, scenes=[dict(id="S01", title="Greyhaven", description="Find the beacon.")])
        elif structured == "memory":
            value = {"entries":[]}
        elif instructions.startswith("Write this scene"):
            value = STORY
        elif instructions.startswith("Compile"):
            gear = {f"tool{i}": label for i,label in enumerate(STORES)}
            gear["helm"] = "Bronze helm"
            value = dict(equipment=gear, entries={"S01_stores":{"flags":dict.fromkeys(gear, True), "once": True}},
                         choices=[dict(choice="S01_start:1", effect={"add":{"cakes":-1}}),
                                  dict(choice="S01_start:2", effect={"flags":{"sabre":False,"coat":False}})])
        elif instructions.startswith("Review the compiled"):
            value = dict(changes=[], ambiguous=[])
        elif instructions.startswith("Classify inventory"):
            types = dict(sabre="weapon", axe="weapon", cap="armour", coat="armour", helm="armour",
                         cakes="food", coins="currency")
            value = {k: types.get(k, "none") for k in json.loads(prompt)}
        else:
            value = "Reach the beacon before the mail boat."
        return Reply(value if isinstance(value, str) else json.dumps(value))


def build(root):
    folder = root / "adventures/Greyhaven"
    folder.mkdir(parents=True)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    shutil.copy(ROOT / "rules.md", root)
    (folder/"brief.md").write_text("# Greyhaven\nRelight a beacon. Carry two weapons, a padded coat, cap and food.")
    (folder/"combat.json").write_text('{"target_fights":0}')
    (folder/"items.json").write_text(json.dumps({"equipped":{"weapon":"sabre","armour":["coat","cap"]}}))
    run(root, "Greyhaven", "all", "offline", SheetAuthor(), artwork=False)
    book, _ = compile_book(folder)
    return folder, book


if __name__ == "__main__":
    import uvicorn
    from gamebook.api import create_app

    with TemporaryDirectory() as directory:
        folder, book = build(Path(directory))
        session = GameSession(book, folder, browser=True, save_pending=False)
        app = create_app(session, folder=folder, save_root=Path(directory) / "saves")
        if {"tests/opening.cjs", "tests/live_book.cjs"}.intersection(sys.argv):
            # This suite intercepts all POSTs and tests an already running reader.
            from fastapi.testclient import TestClient
            with TestClient(app) as client:
                client.post("/api/begin", json={"revision":session.revision}).raise_for_status()
        # Existing read-only browser suites target 8000. The mutating test
        # must only ever receive the URL of a disposable game.
        port = 8000 if sys.argv[1:] else 0
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = Thread(target=server.run, daemon=True)
        thread.start()
        try:
            while not server.started and thread.is_alive():
                time.sleep(.05)
            if not server.started:
                raise RuntimeError("Port 8000 is not available")
            port = server.servers[0].sockets[0].getsockname()[1]
            env = dict(os.environ, SHEET_TEST_URL=f"http://127.0.0.1:{port}")
            subprocess.run(["node", "--test", *(sys.argv[1:] or ["tests/character.cjs"])], check=True, env=env)
        finally:
            server.should_exit = True
            thread.join(3)
