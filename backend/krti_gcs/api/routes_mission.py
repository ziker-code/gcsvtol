"""Endpoint Misi (tab Misi): template KRTI, validasi, preview, upload/download, file."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from ..mission import protocol
from ..mission.builder import build_items, describe, krti_template, validate_mission
from ..mission.files import list_missions, load_mission, save_mission, to_waypoints_file
from ..mission.models import Mission, RawItem
from ..presets.models import MissionLimits
from .context import AppContext
from .deps import api_errors, ctx, require_connected

router = APIRouter(prefix="/api/mission", tags=["misi"])


def _limits(c: AppContext) -> MissionLimits:
    m = c.merged_active()
    return (m.gcs.mission if m and m.gcs.mission else None) or MissionLimits()


def _home(c: AppContext, mission: Mission | None = None) -> tuple[float, float] | None:
    s = c.conn.state
    if s.home_lat is not None:
        return (s.home_lat, s.home_lon)
    if s.lat is not None:
        return (s.lat, s.lon)
    return None


def _home_item(c: AppContext, mission: Mission) -> RawItem:
    h = _home(c)
    alt = c.conn.state.home_alt or 0.0
    if h is None:
        first = next((i for i in mission.items if i.has_position), None)
        h = (first.lat, first.lon) if first else (0.0, 0.0)
    return RawItem(command=mavlink.MAV_CMD_NAV_WAYPOINT, frame=mavlink.MAV_FRAME_GLOBAL,
                   x=int(round(h[0] * 1e7)), y=int(round(h[1] * 1e7)), z=alt, note="home")


@router.get("/config")
def config(c: AppContext = Depends(ctx)):
    m = c.merged_active()
    return {"limits": _limits(c).model_dump(), "drop": m.gcs.drop.model_dump() if m and m.gcs.drop else None,
            "home": _home(c)}


class TemplateBody(BaseModel):
    waypoints_before: list[tuple[float, float]] = []
    target: tuple[float, float]
    waypoints_after: list[tuple[float, float]] = []
    alt: float | None = None
    speed: float | None = None
    end: str = "rtl"


@router.post("/template")
def template(body: TemplateBody, c: AppContext = Depends(ctx)):
    lim = _limits(c)
    return krti_template(body.waypoints_before, body.target, body.waypoints_after,
                        body.alt or lim.default_alt_m, body.speed or lim.default_speed_ms, body.end).model_dump()


@router.post("/validate")
def validate(mission: Mission, c: AppContext = Depends(ctx)):
    m = c.merged_active()
    issues = validate_mission(mission, _limits(c), _home(c), m.gcs.drop if m else None)
    try:
        items = describe(build_items(mission, m.gcs.drop if m else None))
    except ValueError:
        items = []
    return {"issues": [i.to_dict() for i in issues], "ok": not any(i.level == "error" for i in issues),
            "items": items}


@router.post("/upload")
def upload(mission: Mission, c: AppContext = Depends(ctx)):
    """Upload misi, unduh ulang, bandingkan (M-02). Ditolak jika validasi error."""
    with api_errors():
        require_connected(c)
        m = c.merged_active()
        drop = m.gcs.drop if m else None
        issues = validate_mission(mission, _limits(c), _home(c), drop)
        errs = [i.message for i in issues if i.level == "error"]
        if errs:
            raise HTTPException(400, "Misi tidak valid: " + "; ".join(errs[:5]))
        items = build_items(mission, drop)
        if not c.busy.acquire(blocking=False):
            raise HTTPException(409, "Ada operasi lain yang sedang berjalan")
        try:
            protocol.upload(c.conn, items, _home_item(c, mission),
                            progress=lambda i, n: c.hub.publish({"type": "mission_progress", "done": i, "total": n}))
            downloaded = protocol.download(c.conn)
        finally:
            c.busy.release()
        diffs = protocol.compare(items, downloaded)
        c.planned_mission, c.planned_items = mission, items
        c.mission_status.planned_count = len(items)
        c.mission_status.uploaded_count = len(downloaded)
        c.mission_status.verified = not diffs
        c.mission_status.name = mission.name
        c._checklist_cache = (0.0, [])  # noqa: SLF001
        c.event("mission_upload", name=mission.name, items=len(items), verified=not diffs, diffs=diffs)
        return {"items": len(items), "downloaded": len(downloaded), "verified": not diffs, "diffs": diffs}


@router.get("")
def download(c: AppContext = Depends(ctx)):
    with api_errors():
        require_connected(c)
        items = protocol.download(c.conn)
    diffs = protocol.compare(c.planned_items, items) if c.planned_items else None
    return {"items": describe(items), "matches_plan": diffs == [] if diffs is not None else None, "diffs": diffs}


# ---------------------------------------------------------------- file misi (M-06)
@router.get("/files")
def files(c: AppContext = Depends(ctx)):
    return {"missions": list_missions(c.settings.root / "missions")}


@router.get("/files/{name}")
def load(name: str, c: AppContext = Depends(ctx)):
    with api_errors():
        return load_mission(c.settings.root / "missions", name).model_dump()


@router.post("/files")
def save(mission: Mission, c: AppContext = Depends(ctx)):
    with api_errors():
        path = save_mission(c.settings.root / "missions", mission)
    c.event("mission_save", name=mission.name, file=path.name)
    return {"file": path.name}


@router.post("/export.waypoints", response_class=PlainTextResponse)
def export(mission: Mission, c: AppContext = Depends(ctx)):
    m = c.merged_active()
    with api_errors():
        items = build_items(mission, m.gcs.drop if m else None)
    return to_waypoints_file(items, _home_item(c, mission))
