"""Model misi tingkat tinggi yang dibuat di UI (PRD M-01, M-03, M-05)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ItemKind = Literal["takeoff", "waypoint", "drop", "land", "rtl"]


class MissionItem(BaseModel):
    kind: ItemKind
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    alt: float = Field(10.0, description="Ketinggian relatif home (m)")
    speed: float | None = Field(None, gt=0, le=20, description="Kecepatan menuju titik ini (m/s)")
    hold_s: float = Field(0.0, ge=0, le=600, description="Lama diam di waypoint (s)")
    label: str = ""

    @property
    def has_position(self) -> bool:
        return self.lat is not None and self.lon is not None


class Mission(BaseModel):
    name: str = "misi"
    items: list[MissionItem] = Field(default_factory=list)
    note: str = ""


class RawItem(BaseModel):
    """Satu item MAVLink (MISSION_ITEM_INT) - hasil builder, siap diunggah."""

    command: int
    frame: int
    param1: float = 0.0
    param2: float = 0.0
    param3: float = 0.0
    param4: float = 0.0
    x: int = 0  # lat * 1e7
    y: int = 0  # lon * 1e7
    z: float = 0.0
    autocontinue: int = 1
    source: int | None = Field(None, description="Indeks MissionItem asal (untuk tampilan)")
    note: str = ""
