import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from gamebook.compiler import compile_book
from gamebook.player import play
from gamebook.session import GameSession
from gamebook.definition import source_id
from replay_build import EMPTY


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
        (self.folder / "brief.md").write_text("A locked door.")
        opening = dict(EMPTY, quantities=[dict(id="Copper", label="Copper", amount=0)])
        (self.folder / "outline.json").write_text(json.dumps(dict(opening=opening, scenes=[{"id":"S01"}])))
        self.book, errors = compile_book(self.folder)
        self.assertFalse(errors)
        metadata = dict(source=source_id(self.book, opening, None, "A locked door."), opening_balances=["Copper"],
                        start=dict(stats=[], flags={"key": False, "hook": False}, quantities={"Copper": 0}),
                        counted_equipment={"Copper": "Copper"}, equipment={"key": "Brass key"}, notes={"hook": "Found at the hook"},
                        entries={"S01_hook": {"flags": {"key": True, "hook": True}, "add": {"Copper": 1}, "once": True}},
                        choices=[dict(passage="S01_start", label="If you have the key, unlock the door.",
                                      target="S01_end", flags={"key": True}, display="Unlock the door.")])
        (self.folder / "state.json").write_text(json.dumps(metadata), encoding="utf-8")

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

    def test_explicit_zero_for_tracked_balances(self):
        session = GameSession(self.book, self.folder)
        self.assertEqual(session.view()["character"]["equipment"], ["Copper: 0"])
        self.assertNotIn("Copper", session.view()["character"]["stats"])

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
        with TestClient(create_app(session, save_root=self.folder / 'browser')) as client:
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
        with TestClient(create_app(session, save_root=self.folder / 'browser')) as client:
            title = client.get("/api/game").json()
            self.assertFalse(title["started"])
            initial = client.post("/api/begin", json={"revision": title["revision"]}).json()
            rev = initial["revision"]
            def send(cid, revision):
                return client.post("/api/choice", json=dict(choice_id=cid, revision=revision))
            self.assertEqual(initial["paragraphs"], ["A **locked** door.", "There is a hook."])
            self.assertEqual(send("S01_start:1", rev).status_code, 400)
            self.assertEqual(client.get("/api/game").json(), initial)
            with ThreadPoolExecutor(2) as pool:
                codes = sorted(pool.map(lambda _: send("S01_start:2", rev).status_code, range(2)))
            self.assertEqual(codes, [200, 409])
            gained = client.get("/api/game").json()
            self.assertEqual(gained, client.get("/api/game").json())
            self.assertEqual(gained["character"]["stats"], {})
            self.assertEqual(gained["character"]["equipment"], ["Brass key", "Copper: 1"])
            self.assertEqual(gained["character"]["notes"], ["Found at the hook"])
            self.assertEqual(gained["revision"], rev + 1)
            item = client.get("/api/bookmarks").json()["slots"][0]
            body = dict(revision=rev + 1, slot=1, token=item["token"], name="Hook")
            saved = client.post("/api/bookmarks/save", json=body).json()["slots"][0]
            self.assertEqual(saved["stats"], {})
            self.assertEqual(send("S01_hook:1", rev + 1).json()["revision"], rev + 2)
            self.assertFalse(session.save.exists())

        resumed = GameSession(self.book, self.folder, save_pending=False)
        with TestClient(create_app(resumed, save_root=self.folder / 'browser')) as client:
            before = client.get("/api/game").json()
            self.assertEqual(before["character"], gained["character"])
            self.assertEqual(before["choices"], gained["choices"])
            self.assertEqual(before, client.get("/api/game").json())
        self.assertFalse(session.save.exists())
