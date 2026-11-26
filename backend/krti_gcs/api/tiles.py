"""Proxy + cache tile peta agar peta tetap jalan offline di lapangan (PRD 8 - Offline).

Tile diminta UI di /tiles/{z}/{x}/{y}.png. Jika ada di cache (tiles_cache/), langsung dikirim.
Jika belum ada dan laptop online, tile diambil dari server tile, disimpan, lalu dikirim.

Cara menyiapkan peta offline:
1. Sebelum ke lapangan (masih online), buka tab Misi/Terbang dan geser/zoom di area lapangan
   pada zoom yang akan dipakai → tile tersimpan otomatis di tiles_cache/.
2. Atau isi tiles_cache/{z}/{x}/{y}.png dengan tile milik tim sendiri (mis. hasil ortofoto lapangan).

Kebijakan tile OpenStreetMap melarang bulk download / prefetch massal, jadi aplikasi ini sengaja
TIDAK menyediakan pengunduh massal untuk server OSM. Ganti sumber tile lewat env KRTI_TILE_URL.
"""
from __future__ import annotations

import os

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from .. import __version__

router = APIRouter(tags=["peta"])
TILE_URL = os.environ.get("KRTI_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
USER_AGENT = os.environ.get("KRTI_TILE_UA", f"KRTI-GCS/{__version__} (ground station tim VTOL; cache tile lokal)")


@router.get("/tiles/{z}/{x}/{y}.png")
async def tile(z: int, x: int, y: int, request: Request):
    if not (0 <= z <= 20 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(400, "koordinat tile tidak valid")
    root = request.app.state.ctx.settings.tiles_dir
    path = root / str(z) / str(x) / f"{y}.png"
    if path.exists():
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "max-age=86400"})
    headers = {"User-Agent": USER_AGENT, "Referer": str(request.base_url)}
    try:
        async with httpx.AsyncClient(timeout=4.0, headers=headers) as client:
            r = await client.get(TILE_URL.format(z=z, x=x, y=y))
    except httpx.HTTPError:
        raise HTTPException(404, "tile tidak ada di cache dan tidak ada internet") from None
    if r.status_code != 200 or "x-blocked" in r.headers:
        # Jangan pernah menyimpan tile "Access blocked" ke cache.
        raise HTTPException(502, f"server tile menolak ({r.status_code} {r.headers.get('x-blocked', '')})".strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return Response(r.content, media_type="image/png")
