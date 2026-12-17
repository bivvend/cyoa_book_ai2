"""Loopback API for one shared game session; no browser-supplied state."""
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from .session import GameSession, UnavailableChoice


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    choice_id: str
    revision: int


def create_app(session):
    app = FastAPI(title="Gamebook")
    lock = Lock()

    preview = Path(__file__).with_name("preview")
    app.mount("/preview/assets", StaticFiles(directory=preview / "assets"), name="preview-assets")

    @app.get("/preview", include_in_schema=False)
    def preview_book():
        return FileResponse(preview / "index.html", headers={
            "Content-Security-Policy": "default-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'",
        })

    @app.get("/api/game")
    def game():
        with lock:
            return session.view()

    @app.post("/api/choice")
    def choose(selection: Selection):
        with lock:
            if selection.revision != session.revision:
                raise HTTPException(409, "Stale revision; fetch /api/game")
            try:
                return session.choose(selection.choice_id)
            except UnavailableChoice as exc:
                raise HTTPException(400, str(exc)) from exc

    return app


def serve(book, folder, *, resume=False):
    import uvicorn

    session = GameSession(book, folder, save_pending=False)
    if resume and not session.load():
        raise ValueError("Could not resume saved progress")
    print("Game API: http://127.0.0.1:8000/api/game", flush=True)
    print("Interactive docs: http://127.0.0.1:8000/docs", flush=True)
    print("Sample book (not live play): http://127.0.0.1:8000/preview", flush=True)
    uvicorn.run(create_app(session), host="127.0.0.1", port=8000, workers=1)
