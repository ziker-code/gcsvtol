"""Konfigurasi path dan default aplikasi.

Semua path bisa ditimpa lewat environment variable agar mudah dites dan dipindah:
- KRTI_ROOT      : root repo (default: dua tingkat di atas paket ini)
- KRTI_PRESETS   : folder preset YAML (default: <root>/presets)
- KRTI_HISTORY   : folder snapshot & laporan per unit (default: <root>/history)
- KRTI_LOGS      : folder log sesi (default: <root>/logs)
- KRTI_TILES     : folder cache tile peta (default: <root>/tiles_cache)
- KRTI_FIRMWARE  : versi metadata default (default: 4.6.3)
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = PACKAGE_DIR.parents[1]


def _p(env: str, default: Path) -> Path:
    v = os.environ.get(env)
    return Path(v).resolve() if v else default


@dataclass
class Settings:
    root: Path = field(default_factory=lambda: _p("KRTI_ROOT", DEFAULT_ROOT))
    presets_dir: Path | None = None
    history_dir: Path | None = None
    logs_dir: Path | None = None
    tiles_dir: Path | None = None
    default_firmware: str = field(default_factory=lambda: os.environ.get("KRTI_FIRMWARE", "4.6.3"))
    param_meta_dir: Path = PACKAGE_DIR / "data" / "param_meta"
    frontend_dist: Path | None = None

    def __post_init__(self) -> None:
        self.presets_dir = self.presets_dir or _p("KRTI_PRESETS", self.root / "presets")
        self.history_dir = self.history_dir or _p("KRTI_HISTORY", self.root / "history")
        self.logs_dir = self.logs_dir or _p("KRTI_LOGS", self.root / "logs")
        self.tiles_dir = self.tiles_dir or _p("KRTI_TILES", self.root / "tiles_cache")
        self.frontend_dist = self.frontend_dist or (self.root / "frontend" / "dist")


# Laju stream telemetri (Hz) per pesan MAVLink, PRD 6.2: attitude 10 Hz, posisi 5 Hz, status 1-2 Hz.
STREAM_RATES_HZ: dict[str, float] = {
    "ATTITUDE": 10,
    "GLOBAL_POSITION_INT": 5,
    "VFR_HUD": 5,
    "GPS_RAW_INT": 2,
    "SYS_STATUS": 2,
    "BATTERY_STATUS": 1,
    "HOME_POSITION": 0.5,
    "MISSION_CURRENT": 1,
    "SERVO_OUTPUT_RAW": 2,
    "EKF_STATUS_REPORT": 1,
}

# Ambang indikator heartbeat (detik), PRD 6.2.
HEARTBEAT_GREEN_S = 2.0
HEARTBEAT_YELLOW_S = 5.0

# Ambang RTK (PRD 6.4) - nilai awal, sesuaikan dari uji lapangan.
RTK_MIN_SATS = 10
RTK_MAX_HDOP = 1.0
RTK_MAX_CORRECTION_AGE_S = 5.0
