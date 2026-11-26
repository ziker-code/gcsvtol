"""Helper bersama untuk route API."""
from __future__ import annotations

from contextlib import contextmanager

from fastapi import HTTPException, Request

from ..connection.manager import CommandError
from ..mission.protocol import MissionError
from ..presets.store import PresetError
from ..presets.uploader import TransportError, UploadBlocked
from ..safety.confirm import TokenError
from .context import AppContext


def ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def require_connected(c: AppContext) -> None:
    if not c.conn.connected:
        raise HTTPException(409, "Drone belum terhubung")


@contextmanager
def api_errors():
    """Ubah exception domain menjadi HTTP error berbahasa Indonesia."""
    try:
        yield
    except HTTPException:
        raise
    except TokenError as e:
        raise HTTPException(403, str(e)) from e
    except (UploadBlocked, PresetError, CommandError, MissionError, ValueError) as e:
        raise HTTPException(400, str(e)) from e
    except (TransportError, ConnectionError) as e:
        raise HTTPException(503, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, f"tidak ditemukan: {e}") from e
