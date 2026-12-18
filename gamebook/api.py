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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .bookmarks import Bookmarks, ProgressChanged
from .cover import endpaper_art, presentation
from .rulebook import reader_rules
from .session import GameSession, UnavailableChoice


class Revision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    revision: int


class Confirm(Revision):
    confirm: bool


class Slot(Revision):
    slot: int = Field(ge=1, le=3)
    token: str = Field(description="Current slot token from GET /api/bookmarks")


class Save(Slot):
    name: str = Field(min_length=1, max_length=48)
    replace: bool = False

    @field_validator("name")
    @classmethod
    def readable(cls, value):
        if not value.strip() or not value.isprintable():
            raise ValueError("Enter a short bookmark name")
        return value.strip()


class ConfirmSlot(Slot):
    confirm: bool


class Selection(Revision):
    choice_id: str


class Action(Revision):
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


def create_app(session, *, folder=None, save_root=None):
    app = FastAPI(title="Gamebook")
    lock = Lock()
    saves = Bookmarks(session, save_root)
    app.state.save_directory = saves.directory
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
        view["started"] = True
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
                return saves.game.active.peek_character(saves.game.notes())

    @app.get("/play", include_in_schema=False)
    def live_book():
        with lock:
            data = json.dumps(dict(cover, progress=saves.started, problem=saves.problem))
        html = template.replace('<main ', f'<main data-phase="closed" data-cover="{escape(data)}" ')
        html = html.replace("<!-- rules -->", '<button class="game-ribbon" type="button">Game</button><!-- rules -->')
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

    @app.exception_handler(ProgressChanged)
    async def progress_changed(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(OSError)
    async def storage_error(request, exc):
        logging.getLogger(__name__).warning("Save failed: %s", exc)
        return JSONResponse({"detail": "Could not save progress. Check local storage and retry."}, status_code=500)

    def check(command, *, playing=False):
        if command.revision != saves.game.revision:
            raise HTTPException(409, "Stale revision; refresh the game")
        if playing and not saves.started:
            raise HTTPException(409, "Begin or load an adventure first")
        return saves.game

    def confirmed(command):
        if not command.confirm:
            raise HTTPException(400, "Confirmation required")

    def slot_info(command, *, playing=False):
        check(command, playing=playing)
        path = saves.path(command.slot)
        entry, candidate = saves.inspect(path)
        if command.token != entry["token"]:
            raise HTTPException(409, "Bookmark changed; refresh the list")
        return path, entry, candidate

    def view():
        if saves.started:
            return player_view(saves.game.view())
        return dict(started=False, revision=saves.game.revision, problem=saves.problem,
                    character=saves.game.active.peek_character(saves.game.notes()))

    @app.get("/api/game")
    def game():
        """Read without rolling. If started is false, POST /api/begin with this revision."""
        with lock:
            return view()

    @app.post("/api/begin")
    def begin(command: Revision):
        """Start once. To discard incompatible progress first confirm /api/restart."""
        with lock:
            check(command)
            if saves.started or saves.problem:
                raise HTTPException(409, "Progress exists; continue or confirm restart")
            candidate = saves.game.fork(blank=True)
            candidate.saved_notes = candidate.notes()
            candidate.active.reset()
            return player_view(saves.commit(candidate))

    @app.get("/api/bookmarks")
    def bookmarks():
        """Three manual slots. Use the returned revision and selected token for writes."""
        with lock:
            return saves.listing()

    @app.post("/api/bookmarks/save")
    def save(command: Save):
        """Set replace=true only after confirming replacement of an occupied or damaged slot."""
        with lock:
            path, entry, _ = slot_info(command, playing=True)
            if entry["status"] != "empty" and not command.replace:
                raise HTTPException(409, "Confirm replacement first")
            saves.write(path, saves.game, command.name)
            return saves.listing()

    @app.post("/api/bookmarks/load")
    def load(command: ConfirmSlot):
        """Replace current progress, including any unreadable autosave, with this bookmark."""
        with lock:
            confirmed(command)
            _, entry, candidate = slot_info(command)
            if not candidate:
                raise HTTPException(400, entry.get("reason", "Unused bookmark"))
            return player_view(saves.commit(candidate, replace=True))

    @app.post("/api/bookmarks/erase")
    def erase(command: ConfirmSlot):
        """Erase one manual bookmark, never current progress."""
        with lock:
            confirmed(command)
            path, entry, _ = slot_info(command)
            if entry["status"] == "empty":
                raise HTTPException(400, "Unused bookmark")
            path.unlink()
            return saves.listing()

    @app.post("/api/restart")
    def restart(command: Confirm):
        """Discard current progress only. Rolls are deferred to the next Begin."""
        with lock:
            check(command)
            confirmed(command)
            if not saves.started and not saves.problem:
                raise HTTPException(409, "No current progress")
            saves.restart()
            return dict(started=False, revision=saves.game.revision)

    @app.post("/api/action")
    def act(command: Action):
        """Use a character.actions ID and the latest revision. Only reduce takes an amount."""
        with lock:
            candidate = check(command, playing=True).fork()
            try:
                candidate.action(command.action, command.id, command.amount, persist=False)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            return player_view(saves.commit(candidate))

    @app.post("/api/choice")
    def choose(selection: Selection):
        with lock:
            candidate = check(selection, playing=True).fork()
            try:
                candidate.choose(selection.choice_id)
            except UnavailableChoice as exc:
                raise HTTPException(400, str(exc)) from exc
            return player_view(saves.commit(candidate))

    return app


def serve(book, folder, *, resume=False):
    import uvicorn

    session = GameSession(book, folder, save_pending=False, browser=True)
    # --resume remains accepted; browser progress is always detected.
    app = create_app(session, folder=folder)
    print(f"Browser saves: {app.state.save_directory}", flush=True)
    print("Play: http://127.0.0.1:8000/play", flush=True)
    print("Game API: http://127.0.0.1:8000/api/game", flush=True)
    print("Interactive docs: http://127.0.0.1:8000/docs", flush=True)
    print("Sample book (not live play): http://127.0.0.1:8000/preview", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1)
