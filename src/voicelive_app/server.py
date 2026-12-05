"""FastAPI server: serves the web UI and bridges each browser WebSocket to a Voice Live session.

    uvicorn voicelive_app.server:app --app-dir src        (or: make run)
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .auth import close_credential, make_async_credential
from .bridge import VoiceLiveBridge
from .config import PROJECT_ROOT, ConfigError, Settings

WEB_DIR = PROJECT_ROOT / "web"
log = logging.getLogger("voicelive_app")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = None
    app.state.config_error = None
    app.state.credential = None
    try:
        app.state.settings = Settings.from_env()
        app.state.credential = make_async_credential(app.state.settings)
        s = app.state.settings
        log.info("Voice Live %s mode · %s · auth=%s", s.mode, s.websocket_url, s.auth_mode)
    except ConfigError as exc:
        app.state.config_error = str(exc)
        log.error("%s", exc)
    yield
    if app.state.credential is not None:
        await close_credential(app.state.credential)


app = FastAPI(title="Realtime Voice Agent", version=__version__, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/config")
async def config() -> JSONResponse:
    if app.state.config_error:
        return JSONResponse({"error": app.state.config_error}, status_code=503)
    return JSONResponse({"version": __version__, **app.state.settings.public_view()})


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok" if app.state.settings else "misconfigured"}


def _same_origin(ws: WebSocket) -> bool:
    """Reject cross-site WebSocket connections (another site driving your agent via your browser)."""
    origin = ws.headers.get("origin")
    if not origin:
        return True  # non-browser clients
    return urlparse(origin).netloc == ws.headers.get("host")


@app.websocket("/ws")
async def voice_socket(ws: WebSocket) -> None:
    if not _same_origin(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    if app.state.config_error:
        await ws.send_json({"kind": "status", "state": "error", "detail": app.state.config_error})
        await ws.close()
        return
    bridge = VoiceLiveBridge(ws, app.state.settings, app.state.credential)
    await bridge.run()
    try:
        await ws.close()
    except RuntimeError:
        pass  # already closed by the browser
