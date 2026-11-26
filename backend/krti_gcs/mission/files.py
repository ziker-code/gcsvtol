"""Simpan / muat misi sebagai file (PRD M-06).

- Format utama: JSON (`missions/<nama>.json`) berisi Mission tingkat tinggi (bisa diedit lagi di UI).
- Ekspor: format QGC WPL 110 (`.waypoints`) agar bisa dibuka di Mission Planner sebagai cadangan.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..presets.history import safe_name
from .models import Mission, RawItem


def save_mission(folder: Path, mission: Mission) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{safe_name(mission.name)}.json"
    path.write_text(json.dumps(mission.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_mission(folder: Path, name: str) -> Mission:
    path = folder / f"{safe_name(name)}.json"
    return Mission.model_validate_json(path.read_text(encoding="utf-8"))


def list_missions(folder: Path) -> list[str]:
    if not folder.exists():
        return []
    return sorted(p.stem for p in folder.glob("*.json"))


def to_waypoints_file(items: list[RawItem], home: RawItem) -> str:
    lines = ["QGC WPL 110"]
    for seq, it in enumerate([home] + items):
        lines.append("\t".join(str(v) for v in [
            seq, 1 if seq == 0 else 0, it.frame, it.command,
            it.param1, it.param2, it.param3, it.param4,
            f"{it.x / 1e7:.7f}", f"{it.y / 1e7:.7f}", f"{it.z:.2f}", it.autocontinue,
        ]))
    return "\n".join(lines) + "\n"
