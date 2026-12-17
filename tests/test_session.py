import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from gamebook.compiler import compile_book
from gamebook.player import play
from gamebook.session import GameSession


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "scenes").mkdir()
        (self.folder / "scenes/S01.md").write_text(
            "## S01_start\nA **locked** door.\n\nThere is a hook.\n"
            "- If you have the key, unlock the door. -> S01_end\n"
            "- Search the hook. -> S01_hook\n"
            "## S01_hook\nYou find a key.\n- Look again. -> S01_hook\n- Return. -> S01_start\n"
            "## S01_end\nYou step through.\n\n**The End**\n", encoding="utf-8")
        metadata = dict(start=dict(quantities={"Copper": 0}), equipment={"key": "Brass key"}, notes={"key": "Found at the hook"},
                        entries={"S01_hook": {"flags": {"key": True}, "add": {"Copper": 1}, "once": True}},
                        choices=[dict(passage="S01_start", label="If you have the key, unlock the door.",
                                      target="S01_end", flags={"key": True}, display="Unlock the door.")])
        (self.folder / "state.json").write_text(json.dumps(metadata), encoding="utf-8")
        self.book, errors = compile_book(self.folder)
        self.assertFalse(errors)

    def test_terminal_and_session_route(self):
        frames, lines = [], []
        commands = iter(["1", "1", "2", "1", "q"])
        def ask(_):
            frames.append(lines.copy())
            lines.clear()
            return next(commands)
        play(self.book, self.folder, ask=ask, show=lines.append)
        session = GameSession(self.book, self.folder)
        ids = ["S01_start:2", "S01_hook:1", "S01_hook:2", "S01_start:1"]
        for i, frame in enumerate(frames):
            view = session.view()
            self.assertIn(session.passage.body, frame)
            self.assertEqual([line.split(". ", 1)[1] for line in frame if line[:1].isdigit()],
                             [choice["text"] for choice in view["choices"]])
            self.assertTrue(all(line in frame for line in session.active.display("")))
            if i < len(ids):
                session.choose(ids[i])
        self.assertTrue(view["ended"])
        self.assertIn("**The End**", view["paragraphs"])

    def test_sheet_resource_identity_and_zero_balances(self):
        path = self.folder / "state.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["start"] = dict(flags={"food": True, "hidden": True},
                             quantities={"crowns": 3, "pennies": 8, "food": 2})
        data["equipment"]["food"] = "Rations"
        data["counted_equipment"] = {"crowns": "Silver crowns", "pennies": "Copper pennies",
                                     "food": "Days’ rations"}
        data["entries"]["S01_hook"]["add"] = {"crowns": -3}
        path.write_text(json.dumps(data), encoding="utf-8")
        session = GameSession(self.book, self.folder)
        before = session.view()["character"]
        self.assertCountEqual(before["equipment"], ["Days’ rations: 2", "Silver crowns: 3", "Copper pennies: 8"])
        self.assertEqual(set(before["stats"]), {"SKILL", "ENDURANCE", "FORTUNE"})
        after = session.choose("S01_start:2")["character"]
        self.assertCountEqual(after["equipment"], ["Brass key", "Days’ rations: 2", "Silver crowns: 0", "Copper pennies: 8"])
        self.assertIn("Silver crowns: 0", session.active.display("")[1])
        self.assertNotIn("hidden", json.dumps(after))

    def test_book_preview_is_local_and_isolated(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("Install requirements-api.txt for HTTP tests")
        from gamebook.api import create_app

        session = GameSession(self.book, self.folder)
        session.choose("S01_start:2")
        session.write_save()
        saved = session.save.read_bytes()
        with TestClient(create_app(session)) as client:
            before = client.get("/api/game").json()
            page = client.get("/preview")
            self.assertEqual(page.status_code, 200)
            self.assertIn("connect-src 'none'", page.headers["content-security-policy"])
            self.assertNotIn("/preview", client.get("/openapi.json").json()["paths"])
            self.assertEqual(client.get("/docs").status_code, 200)
            for asset in ("book.css", "preview.js", "spread.js", "book.webp", "village.webp",
                          "inn.webp", "key.webp", "walnut.webp", "OoohBaby.ttf", "curl.svg"):
                with self.subTest(asset=asset):
                    response = client.get("/preview/assets/" + asset)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.content)
            for path in ("/preview/state.json", "/preview/assets/%2e%2e/index.html",
                         "/preview/assets/%2e%2e/%2e%2e/api.py"):
                self.assertEqual(client.get(path).status_code, 404)
            self.assertEqual(client.get("/api/game").json(), before)
            self.assertEqual(session.save.read_bytes(), saved)

    def test_api_repeat_resume_and_concurrent_click(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("Install requirements-api.txt for HTTP tests")
        from gamebook.api import create_app

        session = GameSession(self.book, self.folder)
        with TestClient(create_app(session)) as client:
            initial = client.get("/api/game").json()
            def send(cid, revision):
                return client.post("/api/choice", json=dict(choice_id=cid, revision=revision))
            self.assertEqual(initial["paragraphs"], ["A **locked** door.", "There is a hook."])
            self.assertEqual(send("S01_start:1", 0).status_code, 400)
            self.assertEqual(client.get("/api/game").json(), initial)
            with ThreadPoolExecutor(2) as pool:
                codes = sorted(pool.map(lambda _: send("S01_start:2", 0).status_code, range(2)))
            self.assertEqual(codes, [200, 409])
            gained = client.get("/api/game").json()
            self.assertEqual(gained, client.get("/api/game").json())
            self.assertEqual(gained["character"]["stats"]["Copper"], {"current": 1})
            self.assertEqual(gained["character"]["equipment"], ["Brass key"])
            self.assertEqual(gained["character"]["notes"], ["Found at the hook"])
            self.assertEqual(gained["revision"], 1)
            self.assertEqual(send("S01_hook:1", 1).json()["revision"], 2)
            self.assertFalse(session.save.exists())

        session.write_save()
        saved = session.save.read_bytes()
        resumed = GameSession(self.book, self.folder, save_pending=False)
        self.assertTrue(resumed.load())
        with TestClient(create_app(resumed)) as client:
            before = client.get("/api/game").json()
            self.assertEqual(before["character"], gained["character"])
            self.assertEqual(before, client.get("/api/game").json())
        self.assertEqual(session.save.read_bytes(), saved)
