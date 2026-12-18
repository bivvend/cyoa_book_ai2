"""Real CLI -> model boundary replay -> compiler -> both readers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import main
from ai import Reply
from gamebook import action_rules
from gamebook.compiler import compile_book
from gamebook.definition import validate
from gamebook.player import play
from gamebook.session import GameSession
from gamebook.verify import verify_build
from replay_build import ROOT, EMPTY

BRIEF = ROOT / "tests/fixtures/ferry_brief.md"
EXPECTED = ["food", "weapon", "weapon", "armour", "currency", "plot"]
STORY = """## S01_start
The ferry is leaving.
- Run to the pier. -> S01_pier
- Visit the clerk. -> S01_office

## S01_office
The clerk gives you a sealed letter.
- Reach the pier. -> S01_pier

## S01_pier
You lose four Endurance and a silver penny on the slippery steps.
- Give a loaf to the prisoner. -> S01_gate
- Surrender the sword. -> S01_gate
- Leave. -> S01_end

## S01_gate
Only a thin rope holds the bell.
- Use the knife. -> S01_end
- Leave. -> S01_end

## S01_end
The boat sails.
**The End**
"""


class FerryAuthor:
    def __init__(self):
        self.batches = []
        self.responses = []
        self.extra = False

    def generate(self, model, instructions, prompt, *, structured, on_poll):
        if instructions.startswith("Develop"):
            assert BRIEF.read_text().strip() in prompt
            answer = "Reach the ferry directly or via the tollhouse."
        elif structured == "outline":
            opening = dict(EMPTY, situation="Board the ferry.", stats=[
                dict(id=k, label=k.title(), initial=v, minimum=0, maximum="initial")
                for k, v in [("endurance", 20), ("fortune", 9), ("skill", 8)]],
                equipment=[dict(id=k, label=v) for k, v in [
                    ("blade", "Hunting knife"), ("sword", "Short sword"), ("mail", "Chainmail shirt")]],
                quantities=[dict(id=k, label=v, amount=n) for k, v, n in [
                    ("rye", "Rye loaves", 2), ("silver", "Silver pennies", 6)]])
            answer = dict(opening=opening, scenes=[dict(id="S01", title="Ferry", description="A choice.")])
        elif instructions.startswith("Write this scene"):
            answer = STORY
            if self.extra:
                answer = answer.replace("sealed letter.", "sealed letter. You fashion a cord from twine.")
        elif structured == "memory":
            answer = {"entries": []}
        elif instructions.startswith("Compile"):
            answer = dict(equipment={"seal": "Sealed letter"}, private=["waited"],
                notes={"bell": "The ferry is late."},
                entries={"S01_office": {"flags": {"seal": True}},
                         "S01_pier": {"add": {"endurance": -4, "silver": -1}}},
                choices=[dict(choice="S01_pier:1", effect={"add": {"rye": -1}}),
                         dict(choice="S01_pier:2", flags={"sword": True}, effect={"flags": {"sword": False}}),
                         dict(choice="S01_gate:1", flags={"blade": True})])
            if self.extra:
                answer["equipment"]["line"] = "Braided cord"
                answer["entries"]["S01_office"]["flags"]["line"] = True
        elif instructions.startswith("Review the compiled"):
            answer = {"changes": [], "ambiguous": []}
        elif instructions.startswith("Classify inventory"):
            batch = json.loads(prompt)
            self.batches.append(batch)
            types = dict(rye="food", blade="weapon", sword="weapon", mail="armour",
                         silver="currency", seal="plot", line="none")
            answer = {k: types[k] for k in batch}
            if self.responses:
                answer = self.responses.pop(0)
                if isinstance(answer, Exception):
                    raise answer
        else:
            answer = "The ferry leaves."
        return Reply(answer if isinstance(answer, str) else json.dumps(answer))


class ItemTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        self.folder = self.root / "adventures/Trial"
        self.path = self.folder / "state.json"
        self.author = FerryAuthor()

    def cli(self, *args):
        out = StringIO()
        with patch.object(main, "__file__", str(self.root / "main.py")), patch("ai.Author", return_value=self.author), \
                patch("sys.argv", ["main.py", "--adventure", "Trial", *args]), redirect_stdout(out):
            main.main()
        return out.getvalue()

    def build(self):
        return self.cli("--brief", str(BRIEF), "--complete", "--no-art", "--verify", "--expect-types", *EXPECTED)

    def load(self):
        return GameSession(compile_book(self.folder)[0], self.folder)

    def test_clean_generation_forced_rerun_and_new_branch_inventory(self):
        self.assertFalse(self.folder.exists())
        report = self.build()
        self.assertIn("4 sheet actions exercised", report)
        self.assertEqual(len(self.author.batches), 1)
        self.assertEqual(set(self.author.batches[0]), {"rye","blade","sword","mail","silver","seal"})
        self.assertIn("clerk", str(self.author.batches[0]["seal"]))
        session = self.load()
        self.assertEqual(session.active.spec["item_types"], dict(rye="food", blade="weapon",
            sword="weapon", mail="armour", silver="currency", seal="plot"))
        self.assertFalse(session.save.exists())
        self.assertNotIn("Sealed letter", session.view()["character"]["equipment"])
        self.assertIn("Sealed letter", session.choose("S01_start:2")["character"]["equipment"])
        session.write_save()
        before = session.save.read_bytes()
        self.cli("--complete", "--verify")
        self.assertEqual(len(self.author.batches), 1)
        self.cli("--classify-items", "--verify", "--expect-types", *EXPECTED)
        self.assertEqual(len(self.author.batches), 2)
        self.assertEqual(session.save.read_bytes(), before)
        self.assertTrue(self.load().load())
        for extra in (True, False):
            self.author.extra = extra
            (self.folder / "scenes/S01.md").unlink()
            self.cli("--complete", "--verify")
            self.assertEqual("line" in self.author.batches[-1], extra)
            self.assertEqual("line" in self.load().active.spec["item_types"], extra)
        self.assertEqual(len(self.author.batches), 4)
        self.assertEqual(session.save.read_bytes(), before)

    def test_overrides_cache_and_failures(self):
        self.build()
        setup = self.folder / "items.json"
        setup.write_text(json.dumps(dict(types={"seal":"none"}, equipped={"weapon":"blade"})))
        self.cli("--complete")
        self.assertNotIn("seal", self.author.batches[-1])
        game = self.load()
        self.assertEqual(game.active.spec["item_types"]["seal"], "none")
        self.assertEqual(game.view()["character"]["equipped"], {"weapon":"blade"})
        with (self.root / "prompts/items.md").open("a") as f:
            f.write("Additional instruction.")
        self.cli("--complete")
        self.assertEqual(len(self.author.batches), 3)
        saved = self.path.read_bytes()
        for bad in [{"bogus":"weapon"}, {"blade":"invalid"}, "not JSON", '{"blade":"none","blade":"food"}']:
            self.author.responses = [bad, bad]
            with self.assertRaises(SystemExit) as ex:
                self.cli("--classify-items")
            self.assertEqual(ex.exception.code, 1)
            self.assertEqual(self.path.read_bytes(), saved)
        setup.write_text('{"equipped":{"weapon":"seal"}}')
        with self.assertRaises(SystemExit):
            self.cli("--classify-items")
        self.assertEqual(self.path.read_bytes(), saved)

    def test_none_is_valid_but_does_not_meet_sample_expectations(self):
        self.author.responses = [dict.fromkeys(["blade", "mail", "sword", "rye", "silver", "seal"], "none")]
        with self.assertRaises(SystemExit) as error:
            self.build()
        self.assertEqual(error.exception.code, 1)
        self.assertEqual(set(self.load().active.spec["item_types"].values()), {"none"})
        self.assertIn("6 explicit none, 0 unresolved", self.cli("--complete", "--no-art", "--verify"))

    def test_failure_then_targeted_retry_from_saved_review(self):
        self.author.responses = [RuntimeError("unavailable")]
        with self.assertRaises(SystemExit):
            self.build()
        self.assertFalse(self.path.exists())
        self.author.responses = [{"blade":"weapon", "rye":"wrong"}]
        self.cli("--classify-items", "--verify")
        self.assertEqual(len(self.author.batches), 3)
        self.assertEqual(set(self.author.batches[-1]), set(self.author.batches[0]) - {"blade"})
        spec = self.load().active.spec
        with self.assertRaises(ValueError):
            validate(self.load().book, dict(spec, item_types={}))
        with self.assertRaises(ValueError):
            validate(self.load().book, dict(spec, item_types=dict(spec["item_types"], rye="poison")))
        with self.assertRaisesRegex(ValueError, "Missing expected"):
            verify_build(self.folder, ["currency", "currency"])

    def pier(self):
        self.build()
        game = self.load()
        game.choose("S01_start:1")
        return game

    def test_food_cost_caps_conditions_and_no_reentry(self):
        game = self.pier()
        frame = game.active.state
        self.assertEqual((frame["stats"]["endurance"], frame["initial"]["endurance"]), (16, 20))
        first = game.action("consume","rye")
        self.assertEqual(first["character"]["stats"]["Endurance"]["current"], 20)
        self.assertEqual(game.active.state["stats"]["rye"], 1)
        with self.assertRaises(ValueError):
            game.action("consume","rye")
        self.assertEqual(first, game.view())
        reduced = game.action("reduce","endurance",2)
        self.assertIn(dict(action="consume", id="rye", target="endurance", recovery=2), reduced["character"]["actions"])
        last = game.action("consume","rye")
        self.assertEqual(last["revision"], 4)
        self.assertEqual(game.active.state["stats"]["endurance"], 20)
        self.assertEqual(game.active.state["stats"]["rye"], 0)
        self.assertEqual(game.active.state["stats"]["silver"], 5)
        self.assertNotIn("S01_pier:1", [c["id"] for c in last["choices"]])
        self.assertEqual(game.history, ["S01_start"])
        self.assertEqual(len(game.active.stack), 1)
        other = self.load()
        other.choose("S01_start:1")
        other.action("consume","rye")
        other.choose("S01_pier:1")
        other.action("reduce","endurance",1)
        with self.assertRaises(ValueError):
            other.action("consume","rye")

    def test_custom_floor_and_permitted_scores(self):
        game = self.pier()
        game.active.scores["skill"].minimum = 5
        with patch.object(action_rules, "REDUCIBLE_STATS", {"skill"}):
            with self.assertRaises(ValueError):
                game.action("reduce", "endurance", 1)
            with self.assertRaises(ValueError):
                game.action("reduce", "skill", 4)
            view = game.action("reduce", "skill", 3)
            self.assertEqual(view["character"]["stats"]["Skill"], {"initial":8, "current":5})
            self.assertNotIn("reduce", [a["action"] for a in view["character"]["actions"]])

    def test_configured_recovery_and_zero(self):
        game = self.pier()
        with patch.object(action_rules, "FOOD_TARGET", "fortune"), patch.object(action_rules, "FOOD_RECOVERY", 2):
            game.action("reduce","fortune",3)
            game.action("consume","rye")
            self.assertEqual(game.active.state["stats"]["fortune"], 8)
            self.assertEqual(game.active.state["stats"]["endurance"], 16)
        with patch.object(action_rules, "FOOD_TARGET", "missing"):
            with self.assertRaises(ValueError):
                game.action("consume","rye")
        for key, value in [("skill",1), ("missing",1), ("fortune",9), ("fortune",True),
                           ("fortune",-1), ("fortune",0), ("fortune",1.5)]:
            with self.assertRaises(ValueError):
                game.action("reduce",key,value)
        self.assertFalse(game.action("reduce","fortune",8)["ended"])
        view = game.action("reduce","endurance",16)
        self.assertTrue(view["ended"])
        self.assertEqual(view["choices"], [])
        with self.assertRaises(ValueError):
            game.action("consume","rye")
        self.assertEqual(game.active.state["stats"]["rye"], 1)

    def test_stacks_unique_food_denominations_and_once(self):
        self.build()
        game = self.load()
        # Isolated engine fixture: two copies of a stackable weapon, two
        # distinct balances, and one non-stackable snack.
        spec = game.active.spec
        spec["start"]["quantities"].update(copper=12, darts=2)
        spec["counted_equipment"].update(copper="Copper", darts="Throwing darts")
        spec["start"]["flags"]["apple"] = True
        spec["equipment"]["apple"] = "Apple"
        spec["item_types"].update(apple="food", copper="currency", darts="weapon")
        spec["entries"]["S01_office"].update(once=True, add={"darts":-1, "copper":-3})
        validate(game.book, spec, compiled=True)
        game.view()
        game.action("equip","darts")
        game.choose("S01_start:2")
        self.assertEqual(game.active.state["equipped"], {"weapon":"darts"})
        game.active.enter("S01_office")
        self.assertEqual(game.active.state["stats"]["darts"], 1)
        self.assertEqual(game.active.state["stats"]["copper"], 9)
        self.assertEqual(game.active.state["stats"]["silver"], 6)
        for key in ("silver", "copper", "seal"):
            for action in ("consume", "equip", "unequip"):
                with self.assertRaises(ValueError):
                    game.action(action, key)
        game.active.apply({"add":{"darts":-1}}, "loss")
        self.assertEqual(game.active.state["equipped"], {})
        game.action("reduce", "endurance", 6)
        game.action("consume", "apple")
        self.assertFalse(game.active.state["flags"]["apple"])
        self.assertEqual(game.active.state["stats"]["endurance"], 18)
        self.assertEqual(game.active.state["stats"]["rye"], 2)
        with self.assertRaises(ValueError):
            game.action("consume", "apple")

    def test_slots_and_story_removal(self):
        game = self.pier()
        game.action("equip","blade")
        game.action("equip","mail")
        view = game.action("equip","sword")
        self.assertEqual(view["character"]["equipped"], {"weapon":"sword","armour":["mail"]})
        self.assertIn("Hunting knife", view["character"]["equipment"])
        resumed = self.load()
        self.assertTrue(resumed.load())
        self.assertEqual(resumed.view()["character"], view["character"])
        with self.assertRaises(ValueError):
            resumed.action("unequip","blade")
        next_view = resumed.choose("S01_pier:2")
        self.assertEqual(next_view["character"]["equipped"], {"armour":["mail"]})
        self.assertEqual(next_view["choices"][0]["id"], "S01_gate:1")
        self.assertTrue(resumed.back())
        self.assertEqual(resumed.view()["character"], view["character"])
        self.assertEqual(resumed.action("unequip","mail")["character"]["equipped"], {"weapon":"sword"})

    def test_api_lock_save_failure_and_terminal(self):
        try:
            from fastapi.testclient import TestClient
            from gamebook.api import create_app
        except ImportError:
            self.skipTest("Install requirements-api.txt")
        game = self.pier()
        with TestClient(create_app(game, folder=self.folder, save_root=self.root / "saves")) as client:
            view = client.get("/api/game").json()
            self.assertIn("/api/action", client.get("/openapi.json").json()["paths"])
            body = dict(action="consume", id="rye", revision=view["revision"])
            def post(**changes):
                return client.post("/api/action", json=body | changes)
            for params in [dict(amount=2), dict(id="silver"), dict(id="seal"), dict(id="unknown"),
                           dict(action="equip"), dict(action="unequip"), dict(action="reduce", id="skill",amount=1)]:
                self.assertEqual(post(**params).status_code, 400)
            for params in [dict(slot="weapon"), dict(recovery=8), dict(amount=True), dict(revision="1")]:
                self.assertEqual(post(**params).status_code, 422)
            with patch("gamebook.bookmarks.atomic_write", side_effect=OSError):
                self.assertEqual(post().status_code, 500)
            self.assertEqual(client.get("/api/game").json(), view)
            self.assertFalse(game.save.exists())
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sorted(pool.map(lambda _:post().status_code,range(2))), [200,409])
            self.assertEqual(post().status_code,409)
            after = client.get("/api/game").json()
            self.assertEqual(after["revision"], view["revision"] + 1)
            self.assertIn("Rye loaves: 1", after["character"]["equipment"])
        # Browser play no longer writes the terminal's save.
        self.assertFalse(game.save.exists())
        game.action("consume", "rye")
        output = []
        commands = iter(["y","q"])
        play(game.book, self.folder, ask=lambda _: next(commands), show=output.append)
        self.assertIn("Endurance 20/20", " ".join(output))
        self.assertIn("Rye loaves: 1", " ".join(output))
