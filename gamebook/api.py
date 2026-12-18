"""Loopback API for one shared game session; no browser-supplied state."""
from html import escape
import json
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from .cover import presentation
from .session import GameSession, UnavailableChoice


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    choice_id: str
    revision: int


def published_art(folder, book):
    """Only publish matching, validated PNGs, never the adventure directory."""
    if not folder or not (folder / "illustrations/plan.json").is_file():
        return {}
    from illustrations import pdf_art

    images = pdf_art(Path(__file__).resolve().parents[1], folder, book)
    assets = folder.resolve() / "illustrations/assets"
    return {pid: path for pid, (path, _) in images.items()
            if path.resolve() == assets / pid / path.parent.name / "image.png"}


def create_app(session, *, folder=None):
    app = FastAPI(title="Gamebook")
    lock = Lock()
    images = published_art(folder, session.book)
    keys = {pid: uuid4().hex for pid in images}
    files = {keys[pid]: path for pid, path in images.items()}
    cover, emblem = presentation(folder, session.book.title)
    cover["session"] = uuid4().hex
    cover["adventure"] = folder.name if folder else session.book.title
    if emblem:
        key = uuid4().hex
        files[key] = emblem
        cover["emblem"] = f"/api/illustrations/{key}"

    def player_view(view):
        key = keys.get(view["section"])
        if key:
            view["illustration"] = f"/api/illustrations/{key}"
        return view

    preview = Path(__file__).with_name("preview")
    app.mount("/preview/assets", StaticFiles(directory=preview / "assets"), name="preview-assets")

    @app.get("/preview", include_in_schema=False)
    def preview_book():
        return FileResponse(preview / "index.html", headers={
            "Content-Security-Policy": "default-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'",
        })

    @app.get("/play", include_in_schema=False)
    def live_book():
        with lock:
            data = json.dumps(dict(cover, progress=session.revision > 0))
        html = (preview / "index.html").read_text(encoding="utf-8")
        html = html.replace('<main ', f'<main data-phase="closed" data-cover="{escape(data)}" ')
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

    session = GameSession(book, folder, save_pending=False)
    if resume and not session.load():
        raise ValueError("Could not resume saved progress")
    app = create_app(session, folder=folder)
    print("Play: http://127.0.0.1:8000/play", flush=True)
    print("Game API: http://127.0.0.1:8000/api/game", flush=True)
    print("Interactive docs: http://127.0.0.1:8000/docs", flush=True)
    print("Sample book (not live play): http://127.0.0.1:8000/preview", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1)
