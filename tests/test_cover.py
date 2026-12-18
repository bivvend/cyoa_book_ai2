import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from html import unescape
from pathlib import Path
from unittest.mock import Mock, patch

import config
from gamebook.cover import generate_emblem, plan_cover, presentation
from test_illustrations import png


class CoverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "illustrations/cover.json"
        self.author = Mock()
        self.author.image.return_value = png(128, 128)
        plan_cover(self.folder, {"title": "A Night at Sea", "motif": "a brass bell"})

    def test_one_attempt_per_motif_and_uses_local_override(self):
        with patch.object(config, "ART_COUNT", 0):
            generate_emblem(self.folder, self.author)
        with patch.object(config, "EMBLEM_ENABLED", False):
            generate_emblem(self.folder, self.author)
        self.author.image.assert_not_called()
        generate_emblem(self.folder, self.author)
        generate_emblem(self.folder, self.author)
        self.author.image.assert_called_once()
        request = self.author.image.call_args.args[0]
        self.assertIn("a brass bell", request["prompt"])
        self.assertEqual(request["background"], "transparent")
        self.assertEqual(request["model"], config.ART_IMAGE["model"])
        info, image = presentation(self.folder, "id")
        self.assertEqual(info["title"], "A Night at Sea")
        self.assertTrue(image.is_file())
        self.path.write_text('{"image":"mine.png","motif":"a different subject"}')
        plan_cover(self.folder, {"motif": "do not replace"})
        generate_emblem(self.folder, self.author)
        self.author.image.assert_called_once()
        self.assertIsNone(presentation(self.folder, "id")[1])
        override = self.path.with_name("mine.png")
        override.write_bytes(image.read_bytes())
        self.assertEqual(presentation(self.folder, "id")[1], override)
        self.path.write_text('{"image":"../private.png"}')
        (self.folder / "private.png").write_bytes(image.read_bytes())
        self.assertIsNone(presentation(self.folder, "id")[1])

    def test_failure_is_optional_and_not_retried(self):
        self.author.image.side_effect = RuntimeError("offline")
        with redirect_stdout(io.StringIO()) as log:
            generate_emblem(self.folder, self.author)
            generate_emblem(self.folder, self.author)
        self.assertIn("without retry", log.getvalue())
        self.author.image.assert_called_once()
        self.assertIsNone(presentation(self.folder, "id")[1])

    def test_browser_metadata_is_escaped_scoped_and_read_only(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("Install requirements-api.txt for HTTP tests")
        from gamebook.api import create_app

        session = Mock(revision=0, folder=self.folder)
        session.active.initialized = False
        session.book.title = "folder"
        title = 'A "Bell" & <script> — Dawn'
        self.path.write_text(json.dumps({"title": title, "motif": "secret motif"}))

        def read(client):
            page = client.get("/play")
            self.assertNotIn("secret motif", page.text)
            self.assertNotIn("<script>", page.text)
            data = page.text.split('data-cover="')[1].split('"')[0]
            return json.loads(unescape(data))

        art = self.folder / "front_matter/cover_art.png"
        art.parent.mkdir()
        art.write_bytes(base64.b64decode(png(100, 150).text))
        with TestClient(create_app(session, folder=self.folder, save_root=self.folder / "browser")) as client:
            first = read(client)
            self.assertRegex(first["endpaper"], r"^/api/illustrations/[a-f0-9]{32}$")
            self.assertEqual(client.get(first["endpaper"]).content, art.read_bytes())
            self.assertNotIn("emblem", first)
            self.assertEqual(first["title"], title)
            self.assertFalse(first["progress"])
            session.active.initialized = True
            second = read(client)
            self.assertTrue(second["progress"])
            self.assertEqual(first["session"], second["session"])
            self.assertNotIn("data-cover=", client.get("/preview").text)
        with TestClient(create_app(session, folder=self.folder, save_root=self.folder / "browser")) as client:
            self.assertNotEqual(first["session"], read(client)["session"])
        session.choose.assert_not_called()
        session.view.assert_not_called()
