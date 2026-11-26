"""Denylist parameter kalibrasi & identitas sensor (PRD 5.4).

Parameter yang cocok dengan pola di `presets/denylist.yaml` TIDAK PERNAH diunggah,
walaupun ada di preset, dan validator menolak preset yang memuatnya.
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Dipakai jika presets/denylist.yaml tidak ditemukan (sama dengan PRD 5.4).
DEFAULT_PATTERNS = [
    "COMPASS_OFS*", "COMPASS_DIA*", "COMPASS_ODI*", "COMPASS_MOT*", "COMPASS_DEV_ID*", "COMPASS_PRIO*",
    "INS_ACCOFFS*", "INS_ACCSCAL*", "INS_ACC*_ID", "INS_GYR*_ID", "INS_GYROFFS*",
    "AHRS_TRIM*",
    "RC*_MIN", "RC*_MAX", "RC*_TRIM",
    "BARO*_GND_PRESS",
    "STAT_*",
]


@dataclass
class Denylist:
    patterns: list[str] = field(default_factory=lambda: list(DEFAULT_PATTERNS))

    def match(self, name: str) -> str | None:
        """Kembalikan pola yang cocok, atau None jika parameter boleh diunggah."""
        for p in self.patterns:
            if fnmatch.fnmatchcase(name, p):
                return p
        return None

    def is_denied(self, name: str) -> bool:
        return self.match(name) is not None

    @classmethod
    def load(cls, path: Path) -> "Denylist":
        if not path.exists():
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        patterns = data.get("patterns") or []
        if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
            raise ValueError(f"{path}: 'patterns' harus berupa daftar string")
        return cls([p.strip() for p in patterns if p.strip()])
