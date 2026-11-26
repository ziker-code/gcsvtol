"""Hub WebSocket: menyiarkan telemetri (10 Hz) dan event (statustext, progres upload, RTK) ke UI."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Callable

from fastapi import WebSocket

log = logging.getLogger("krti.ws")


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queue: asyncio.Queue | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.queue = asyncio.Queue(maxsize=2000)

    def publish(self, event: dict) -> None:
        """Aman dipanggil dari thread mana pun."""
        if not self.loop or not self.queue:
            return
        def _put() -> None:
            with contextlib.suppress(asyncio.QueueFull):
                self.queue.put_nowait(event)
        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(_put)

    async def broadcast(self, event: dict) -> None:
        if not self.clients:
            return
        text = json.dumps(event, default=str)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def run(self, snapshot: Callable[[], dict], hz: float = 10.0) -> None:
        """Loop utama: kirim event yang mengantre + snapshot telemetri berkala."""
        assert self.queue is not None
        period = 1.0 / hz
        while True:
            try:
                deadline = self.loop.time() + period
                while True:
                    timeout = deadline - self.loop.time()
                    if timeout <= 0:
                        break
                    try:
                        ev = await asyncio.wait_for(self.queue.get(), timeout)
                    except asyncio.TimeoutError:
                        break
                    await self.broadcast(ev)
                if self.clients:
                    await self.broadcast(snapshot())
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("hub error")
                await asyncio.sleep(0.5)
