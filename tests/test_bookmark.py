"""The rules ribbon reads the same optional Markdown as the print edition."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from gamebook.compiler import compile_book
from gamebook.session import GameSession
from generation import run
from replay_build import Replay, ROOT

try:
    from fastapi.testclient import TestClient
    from gamebook.api import create_app
except ImportError:
    TestClient = None


@unittest.skipUnless(TestClient, "Install requirements-api.txt")
class BookmarkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.rules = root / "rules.md"
        self.rules.write_text("# Original rules")
        self.folder = root / "adventures/harbour"
        self.folder.mkdir(parents=True)
        shutil.copytree(ROOT / "prompts", root / "prompts")
        shutil.copy(ROOT / "adventures/Chimewake/brief.md", self.folder)
        (self.folder / "combat.json").write_text("{}")
        with redirect_stdout(StringIO()):
            run(root, "harbour", "all", "test", Replay())
        self.book = compile_book(self.folder)[0]

    def open(self):
        return GameSession(self.book, self.folder, browser=True, save_pending=False)

    def page(self):
        with TestClient(create_app(self.open(), folder=self.folder, save_root=self.folder.parent.parent / "saves")) as client:
            return client.get("/play").text.split('<template id="rules">')[1].split('</template>')[0]

    def test_optional_source_and_safe_markdown(self):
        self.rules.write_text(
            "\ufeffOpening prose, not a title.\n\n# A very different manual\n\n"
            "1. **Test** *2d6+3*\n2. Wait\n\n| Dice | Value |\n| --- | --- |\n| d6 | 4 |\n\n"
            "<script>alert(1)</script>\n\n![alt](https://invalid.example/image)\n\nThe last line.", encoding="utf-8")
        html = self.page()
        self.assertTrue(html.startswith("<p>Opening prose, not a title.</p>"))
        self.assertEqual(html.count("<h1>A very different manual</h1>"), 1)
        for tag in ["<ol>", "<strong>Test</strong>", "<em>2d6+3</em>", "<table>", "<td>d6</td>"]:
            self.assertIn(tag, html)
        self.assertNotIn("<script", html)
        self.assertNotIn("<img", html)
        self.assertTrue(html.rstrip().endswith("<p>The last line.</p>"))
        for invalid in [b"   ", b"\xff", None]:
            if invalid is None:
                self.rules.unlink()
            else:
                self.rules.write_bytes(invalid)
            with self.assertLogs("gamebook.api", level="WARNING"):
                self.assertIn("unavailable", self.page())
        session = self.open()
        (self.folder / "combat.json").unlink()
        with TestClient(create_app(session, folder=self.folder, save_root=self.folder.parent.parent / "saves")) as client:
            self.assertNotIn('class="bookmark"', client.get("/play").text)
            self.assertEqual(client.get("/api/sheet").status_code, 404)

    def test_no_roll_effect_revision_or_save_change(self):
        session = self.open()
        with TestClient(create_app(session, folder=self.folder, save_root=self.folder.parent.parent / "saves")) as client:
            revision = session.revision
            with patch("gamebook.opening.Score.roll", side_effect=AssertionError("rolled")):
                client.get("/play")
                sheet = client.get("/api/sheet").json()
                self.assertIsNone(sheet["stats"]["Resonance"]["current"])
                self.assertIn("Waxed cord", sheet["equipment"])
                self.assertIsNone(session.active._state)
                self.assertEqual(session.revision, revision)
                self.assertFalse(session.save.exists())
            view = session.choose(session.options()[0][0])
            session.write_save()
            saved = session.save.read_bytes()
            self.assertEqual(client.get("/api/sheet").json(), view["character"])
            self.assertEqual(session.view(), view)
            self.assertEqual(session.save.read_bytes(), saved)

    def test_older_build_keeps_its_save_after_rules_change(self):
        stamp = self.folder / "build/browser-source.txt"
        stamp.unlink()
        session = self.open()
        self.assertTrue(stamp.is_file())
        view = session.choose(session.options()[0][0])
        session.write_save()
        saved = session.save.read_bytes()
        self.rules.unlink()
        resumed = self.open()
        self.assertTrue(resumed.load())
        with self.assertLogs("gamebook.api", level="WARNING"):
            app = create_app(resumed, folder=self.folder, save_root=self.folder.parent.parent / "saves")
        with TestClient(app) as client:
            self.assertIn("unavailable", client.get("/play").text)
            self.assertEqual(client.get("/api/sheet").json(), view["character"])
            self.assertEqual(client.get("/api/game").json(), dict(view, revision=resumed.revision, started=True))
        self.assertEqual(session.save.read_bytes(), saved)

    def test_only_the_rulebook_can_change(self):
        state = self.folder / "state.json"
        before = state.read_bytes()
        self.rules.write_text("Revised text.")
        self.assertEqual(self.page().strip(), "<p>Revised text.</p>")
        self.assertEqual(state.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "stale"):
            GameSession(self.book, self.folder)
        path = self.folder / "scenes/S01.md"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.book = compile_book(self.folder)[0]
        with self.assertRaisesRegex(ValueError, "stale"):
            self.open()
