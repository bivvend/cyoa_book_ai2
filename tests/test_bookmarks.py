"""Browser persistence, with a real compiled book and disposable storage only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gamebook.session import GameSession
from gamebook.state import Sheet
from sheet_build import build

try:
    from fastapi.testclient import TestClient
    from gamebook.api import create_app
except ImportError:
    TestClient = None


@unittest.skipUnless(TestClient, "Install requirements-api.txt")
class BrowserSaves(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with redirect_stdout(StringIO()):
            self.folder, self.book = build(self.root)
        self.store = self.root / "test saves"
        self.directory = self.store / self.folder.name
        self.auto = self.directory / "autosave.json"
        self.a = self.directory / "slot_01.json"
        self.b = self.directory / "slot_02.json"
        self.launch()

    def launch(self, folder=None):
        session = GameSession(self.book, folder or self.folder, browser=True, save_pending=False)
        self.client = TestClient(create_app(session, folder=session.folder, save_root=self.store))
        self.addCleanup(self.client.close)

    def get(self, path="game"):
        return self.client.get("/api/" + path).raise_for_status().json()

    def post(self, path, *, status=200, **data):
        data.setdefault("revision", self.get()["revision"])
        response = self.client.post("/api/" + path, json=data)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def slot(self, number, action, **data):
        item = self.get("bookmarks")["slots"][number-1]
        if action != "save":
            data.setdefault("confirm", True)
        return self.post("bookmarks/" + action, slot=number, token=item["token"], **data)

    def test_title_restart_load_and_roll_once(self):
        with patch("gamebook.opening.Score.roll", return_value=9) as roll:
            self.assertFalse(self.get()["started"])
            self.assertFalse(self.get("bookmarks")["continuation"])
            self.client.get("/play")
            self.get("sheet")
            self.slot(1, "save", name="No game", status=409)
            self.post("restart", confirm=True, status=409)
            self.assertFalse(self.auto.exists())
            roll.assert_not_called()
        self.post("begin")
        self.slot(1, "save", name="The quay")
        for action in ("load", "erase"):
            self.slot(1, action, confirm=False, status=400)
        self.post("restart", confirm=False, status=400)
        self.assertTrue(self.auto.exists())
        self.post("restart", confirm=True)
        self.assertFalse(self.auto.exists())
        with patch("gamebook.opening.Score.roll", side_effect=AssertionError):
            self.launch()
            self.assertFalse(self.get("bookmarks")["continuation"])
            self.assertEqual(self.slot(1, "load")["section"], "S01_start")
            self.post("restart", confirm=True)
        with patch("gamebook.state.Sheet.reset", autospec=True, side_effect=Sheet.reset) as reset:
            self.post("begin")
            self.post("begin", status=409)
            self.get()
            reset.assert_called_once()

    def test_branches_gear_endings_and_relaunch(self):
        self.post("begin")
        self.slot(1, "save", name="A")
        self.post("choice", choice_id="S01_start:3")
        for action, key, extra in [("reduce","endurance",{"amount":6}), ("consume","cakes",{}),
                                   ("equip","axe",{}), ("unequip","coat",{}), ("equip","coat",{})]:
            view = self.post("action", action=action, id=key, **extra)
        self.assertEqual(view["character"]["equipped"], {"weapon":"axe","armour":["cap","coat"]})
        self.assertEqual(view["character"]["stats"]["ENDURANCE"]["current"], 18)
        self.assertEqual(next(item["quantity"] for item in view["character"]["items"] if item["id"] == "cakes"), 1)
        stamp = self.auto.stat().st_mtime_ns
        snapshot = self.auto.read_bytes()
        self.assertEqual(json.loads(snapshot)["run"]["automatic"]["state"]["done"], ["S01_stores"])
        self.slot(2, "save", name="B")
        self.launch()
        self.get("sheet")
        self.client.get("/play")
        self.assertEqual(self.get(), dict(view, revision=self.get()["revision"]))
        self.assertEqual((self.auto.read_bytes(), self.auto.stat().st_mtime_ns), (snapshot, stamp))
        files = [self.a.read_bytes(), self.b.read_bytes()]
        stale = self.get()["revision"]
        self.slot(1, "load")
        self.post("choice", choice_id="S01_start:1", revision=stale, status=409)
        ending = self.post("choice", choice_id="S01_start:1")
        self.launch()
        self.assertTrue(ending["ended"])
        self.assertEqual(self.get(), dict(ending, revision=self.get()["revision"]))
        self.assertEqual(files, [self.a.read_bytes(), self.b.read_bytes()])
        self.assertEqual(self.get("bookmarks")["slots"][2]["status"], "empty")

    def test_stale_slot_and_failed_atomic_replace(self):
        view = self.post("begin")
        listing = self.slot(1, "save", name="../../A")
        before = self.auto.read_bytes()
        self.slot(1, "save", name="No", status=409)
        token = listing["slots"][0]["token"]
        body = dict(slot=1, token=token, revision=view["revision"], replace=True, name="B")
        def write(_):
            return self.client.post("/api/bookmarks/save", json=body).status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(write, range(2))), [200, 409])
        self.post("bookmarks/erase", slot=1, token=token, confirm=True, status=409)
        saved = self.a.read_bytes()
        with patch("gamebook.compiler.os.replace", side_effect=OSError("disk full")):
            self.post("choice", choice_id="S01_start:3", status=500)
            self.slot(1, "save", name="C", replace=True, status=500)
            self.slot(1, "load", status=500)
            self.post("action", action="unequip", id="coat", status=500)
        self.assertEqual(self.get(), view)
        self.assertEqual(self.a.read_bytes(), saved)
        self.assertEqual(set(self.directory.iterdir()), {self.a, self.auto})
        self.slot(1, "erase")
        self.assertEqual(self.auto.read_bytes(), before)
        self.assertFalse(self.a.exists())
        self.post("choice", choice_id="S01_start:3")

    def test_corruption_incompatibility_and_separate_adventures(self):
        self.post("begin")
        self.slot(1, "save", name="A")
        self.slot(2, "save", name="B")
        other = self.folder.with_name("Other")
        shutil.copytree(self.folder, other)
        self.launch(other)
        self.assertFalse(self.get("bookmarks")["continuation"])
        self.post("begin")
        self.slot(1, "save", name="Other")
        self.b.write_bytes((self.store / "Other/slot_01.json").read_bytes())
        self.launch()
        self.slot(2, "load", status=400)
        self.b.write_bytes(b"broken")
        self.auto.write_bytes(b"broken")
        self.post("choice", choice_id="S01_start:3", status=409)
        self.assertEqual(self.auto.read_bytes(), b"broken")
        self.launch()
        listing = self.get("bookmarks")
        self.assertTrue(listing["problem"])
        self.assertEqual([row["status"] for row in listing["slots"]], ["occupied","unavailable","empty"])
        self.post("begin", status=409)
        self.slot(2, "load", status=400)
        self.slot(3, "load", status=400)
        self.assertEqual(self.auto.read_bytes(), b"broken")
        self.slot(1, "load")
        self.slot(2, "save", name="Fixed", replace=True)
        with patch("gamebook.action_rules.FOOD_RECOVERY", 7):
            self.launch()
            self.assertIn("Incompatible", self.get("bookmarks")["problem"])
            self.slot(1, "load", status=400)
            self.post("restart", confirm=True)
            self.post("begin")
        self.assertTrue(self.a.is_file())
