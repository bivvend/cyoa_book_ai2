"""Loopback API for one shared game session; no browser-supplied state."""
from hashlib import sha256
from html import escape
import json
import logging
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from .cover import endpaper_art, presentation
from .rulebook import reader_rules
from .session import GameSession, UnavailableChoice


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    choice_id: str
    revision: int


class Action(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    revision: int
    action: Literal["reduce", "consume", "equip", "unequip"]
    id: str
    amount: int | None = None


def published_art(folder, book):
    """Only publish matching, validated PNGs, never the adventure directory."""
    if not folder or not (folder / "illustrations/plan.json").is_file():
        return {}
    from illustrations import pdf_art

    images = pdf_art(Path(__file__).resolve().parents[1], folder, book)
    assets = folder.resolve() / "illustrations/assets"
    return {pid: path for pid, (path, _) in images.items()
            if path.resolve() == assets / pid / path.parent.name / "image.png"}


def rules_html(folder):
    """Render only the adventure's shared reader text, not arbitrary HTML or URLs."""
    if not folder:
        return None
    try:
        source = reader_rules(folder)
    except (OSError, ValueError) as error:
        logging.getLogger(__name__).warning("Cannot read the rulebook for %s: %s", folder, error)
        return "<p>The rules are unavailable. Use Return to go back to the title page.</p>"
    if source is None:
        return None

    from markdown_it import MarkdownIt
    parser = MarkdownIt("commonmark", {"html": False}).enable("table")
    # Keep the reader offline: print link labels and image descriptions as text.
    parser.renderer.rules["link_open"] = parser.renderer.rules["link_close"] = lambda *args: ""
    parser.renderer.rules["image"] = lambda tokens, i, *_: escape(tokens[i].content)
    return parser.render(source.removeprefix("\ufeff"))


def create_app(session, *, folder=None):
    app = FastAPI(title="Gamebook")
    lock = Lock()
    images = published_art(folder, session.book)
    keys = {pid: uuid4().hex for pid in images}
    files = {keys[pid]: path for pid, path in images.items()}
    cover, emblem = presentation(folder, session.book.title)
    cover["session"] = uuid4().hex
    cover["adventure"] = folder.name if folder else session.book.title
    for name, image in (("emblem", emblem), ("endpaper", endpaper_art(folder))):
        if image:
            key = uuid4().hex
            files[key] = image
            cover[name] = f"/api/illustrations/{key}"

    def player_view(view):
        key = keys.get(view["section"])
        if key:
            view["illustration"] = f"/api/illustrations/{key}"
        return view

    preview = Path(__file__).with_name("preview")
    assets = preview / "assets"
    static = StaticFiles(directory=assets)
    app.mount("/preview/assets", static, name="preview-assets")

    # Version the directory, not just book.js: its relative module imports and
    # CSS dependencies must load from the same build as the page markup.
    template = (preview / "index.html").read_text(encoding="utf-8")
    digest = sha256(template.encode())
    for path in sorted(assets.iterdir()):
        if path.suffix in {".js", ".css"}:
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    prefix = f"/preview/{digest.hexdigest()[:16]}/assets"
    app.mount(prefix, static, name="book-assets")
    template = template.replace("/preview/assets/", prefix + "/")

    @app.get("/preview", include_in_schema=False)
    def preview_book():
        return HTMLResponse(template, headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": "default-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'",
        })

    rules = rules_html(folder)
    if rules is not None:
        @app.get("/api/sheet", include_in_schema=False)
        def sheet():
            with lock:
                return session.active.peek_character(session.notes())

    @app.get("/play", include_in_schema=False)
    def live_book():
        with lock:
            data = json.dumps(dict(cover, progress=session.revision > 0))
        html = template.replace('<main ', f'<main data-phase="closed" data-cover="{escape(data)}" ')
        if rules is not None:
            html = html.replace("<!-- rules -->", '<template id="rules">' + rules + '</template>'
                                '<button class="bookmark" type="button">Rules</button>')
        return HTMLResponse(html, headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'",
        })

    @app.get("/api/illustrations/{key}", include_in_schema=False)
    def illustration(key: str):
        path = files.get(key)
        if not path or not path.is_file():
            raise HTTPException(404, "No illustration")
        return FileResponse(path, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/game")
    def game():
        with lock:
            return player_view(session.view())

    @app.post("/api/action")
    def act(command: Action):
        """Use a character.actions ID and the latest revision from GET /api/game.
        Only reduce takes an amount. Successful actions save progress."""
        with lock:
            if command.revision != session.revision:
                raise HTTPException(409, "Stale revision; fetch /api/game")
            try:
                return player_view(session.action(command.action, command.id, command.amount))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except OSError as exc:
                raise HTTPException(500, "Could not save action; no change made") from exc

    @app.post("/api/choice")
    def choose(selection: Selection):
        with lock:
            if selection.revision != session.revision:
                raise HTTPException(409, "Stale revision; fetch /api/game")
            try:
                return player_view(session.choose(selection.choice_id))
            except UnavailableChoice as exc:
                raise HTTPException(400, str(exc)) from exc

    return app


def serve(book, folder, *, resume=False):
    import uvicorn

    session = GameSession(book, folder, save_pending=False, browser=True)
    if resume and not session.load():
        raise ValueError("Could not resume saved progress")
    app = create_app(session, folder=folder)
    print("Play: http://127.0.0.1:8000/play", flush=True)
    print("Game API: http://127.0.0.1:8000/api/game", flush=True)
    print("Interactive docs: http://127.0.0.1:8000/docs", flush=True)
    print("Sample book (not live play): http://127.0.0.1:8000/preview", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1)
