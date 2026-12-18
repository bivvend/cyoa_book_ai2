import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sheet_build import build
from gamebook.session import GameSession
from gamebook.verify import verify_build
from gamebook.definition import validate


class LoadoutTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.book = build(Path(tmp.name))
        self.session = GameSession(self.book, self.folder)

    def test_generation_swap_loss_and_resume(self):
        verify_build(self.folder)
        game = self.session
        original = game.view()["character"]
        self.assertEqual(original["equipped"], {"weapon":"sabre", "armour":["cap","coat"]})
        game.action("equip", "axe")
        with self.assertRaises(ValueError):
            game.action("equip", "cap")
        self.assertEqual(game.view()["character"]["equipped"], {"weapon":"axe","armour":["cap","coat"]})
        game.action("unequip", "coat")
        self.assertEqual(game.view()["character"]["equipped"]["armour"], ["cap"])
        game.action("equip", "coat")
        game.action("equip", "sabre")
        self.assertEqual(game.view()["character"], original)
        lost = game.choose("S01_start:2")["character"]
        self.assertEqual(lost["equipped"], {"armour":["cap"]})
        game.write_save()
        restored = GameSession(self.book, self.folder)
        self.assertTrue(restored.load())
        self.assertEqual(restored.view()["character"], lost)
        self.assertTrue(restored.back())
        self.assertEqual(restored.view()["character"], original)
        restored.action("unequip", "cap")
        restored.restart()
        self.assertEqual(restored.view()["character"], original)

    def test_single_armour_save_is_read_without_rewriting(self):
        game = self.session
        game.view()
        game.action("unequip", "cap")
        data = json.loads(game.save.read_bytes())
        data["automatic"]["state"]["equipped"]["armour"] = "coat"
        old = json.dumps(data).encode()
        game.save.write_bytes(old)
        restored = GameSession(self.book, self.folder)
        self.assertTrue(restored.load())
        self.assertEqual(restored.view()["character"]["equipped"]["armour"], ["coat"])
        self.assertEqual(game.save.read_bytes(), old)

    def test_multiple_helms_and_invalid_slots(self):
        game = self.session
        game.choose("S01_start:3")
        game.action("equip", "helm")
        self.assertEqual(game.view()["character"]["equipped"]["armour"], ["cap","coat","helm"])
        game.active.apply({"flags":{"cap":False}}, "loss")
        self.assertEqual(game.view()["character"]["equipped"]["armour"], ["coat","helm"])
        for bad in (["coat","coat"], ["axe"], ["helm"], ["missing"], [None], "unknown"):
            with self.assertRaises(ValueError):
                validate(self.book, dict(game.active.spec, start_equipped={"armour":bad}))
        data = json.loads(game.save.read_bytes())
        data["automatic"]["back"][0]["equipped"]["armour"] = ["cap","cap"]
        game.save.write_text(json.dumps(data))
        self.assertFalse(game.load())
