"""Pembuat aplikasi FastAPI: REST /api/*, WebSocket /ws/telemetry, tile peta, dan UI statis."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import Settings
from ..connection.manager import ConnectionManager
from . import routes_flight, routes_mission, routes_presets, tiles
from .context import AppContext

log = logging.getLogger("krti.api")


def create_app(settings: Settings | None = None, conn: ConnectionManager | None = None) -> FastAPI:
    settings = settings or Settings()
    context = AppContext(settings, conn)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        context.hub.bind(asyncio.get_running_loop())
        task = asyncio.create_task(context.hub.run(context.snapshot))
        context.event("app_start", version=__version__)
        context.start_recorder()
        yield
        context.stop_recorder()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        context.rtk.stop()
        context.conn.disconnect()
        context.event("app_stop")

    app = FastAPI(title="KRTI GCS & Preset Manager", version=__version__, lifespan=lifespan)
    app.state.ctx = context
    # UI dev server Vite (port 5173) memanggil backend di port 8000.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    app.include_router(routes_presets.router)
    app.include_router(routes_mission.router)
    app.include_router(routes_flight.router)
    app.include_router(tiles.router)

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__, "presets_errors": len(context.store.errors)}

    @app.websocket("/ws/telemetry")
    async def ws_telemetry(ws: WebSocket):
        await ws.accept()
        context.hub.clients.add(ws)
        try:
            await ws.send_json(context.snapshot())
            while True:
                await ws.receive_text()  # UI tidak mengirim apa-apa; ini menjaga koneksi
        except WebSocketDisconnect:
            pass
        finally:
            context.hub.clients.discard(ws)

    dist = settings.frontend_dist
    if dist and (dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="ui")
    else:
        @app.get("/", response_class=HTMLResponse)
        def no_ui():
            return ("<h2>KRTI GCS backend berjalan</h2><p>UI belum di-build. Jalankan "
                    "<code>cd frontend && npm install && npm run build</code>, atau mode dev "
                    "<code>npm run dev</code> lalu buka http://localhost:5173</p>"
                    "<p>Dokumentasi API: <a href='/docs'>/docs</a></p>")
    return app
