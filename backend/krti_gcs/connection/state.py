"""State telemetri drone yang di-update dari pesan MAVLink (PRD G-01, R-01)."""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field

from ..config import HEARTBEAT_GREEN_S, HEARTBEAT_YELLOW_S

# GPS_RAW_INT.fix_type
FIX_NAMES = {0: "No GPS", 1: "No Fix", 2: "2D", 3: "3D", 4: "DGPS", 5: "RTK Float", 6: "RTK Fixed", 7: "Static", 8: "PPP"}


@dataclass
class StatusText:
    t: float
    severity: int
    text: str


@dataclass
class VehicleState:
    # koneksi
    link: str = "disconnected"  # disconnected | connecting | connected | lost
    device: str | None = None
    last_heartbeat: float = 0.0
    target_system: int = 1
    target_component: int = 1
    firmware: str | None = None
    vehicle_type: int | None = None
    # status
    armed: bool = False
    mode: str = "-"
    system_status: int = 0
    prearm_ok: bool | None = None
    # attitude (derajat)
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    # posisi
    lat: float | None = None
    lon: float | None = None
    alt_rel: float = 0.0
    alt_msl: float = 0.0
    heading: float = 0.0
    groundspeed: float = 0.0
    climb: float = 0.0
    throttle: int = 0
    # baterai
    battery_v: float | None = None
    battery_a: float | None = None
    battery_pct: int | None = None
    # GPS
    fix_type: int = 0
    satellites: int = 0
    hdop: float | None = None
    # home & misi
    home_lat: float | None = None
    home_lon: float | None = None
    home_alt: float | None = None
    mission_seq: int = 0
    # servo
    servo: dict[int, int] = field(default_factory=dict)
    # riwayat
    trail: deque = field(default_factory=lambda: deque(maxlen=2000))
    statustext: deque = field(default_factory=lambda: deque(maxlen=200))

    def heartbeat_age(self, now: float | None = None) -> float | None:
        if not self.last_heartbeat:
            return None
        return (now or time.time()) - self.last_heartbeat

    def heartbeat_color(self, now: float | None = None) -> str:
        age = self.heartbeat_age(now)
        if age is None:
            return "red"
        if age < HEARTBEAT_GREEN_S:
            return "green"
        if age <= HEARTBEAT_YELLOW_S:
            return "yellow"
        return "red"

    def add_trail_point(self, lat: float, lon: float) -> None:
        if self.trail:
            plat, plon = self.trail[-1]
            # simpan hanya jika bergerak > ~0.5 m
            if _dist_m(plat, plon, lat, lon) < 0.5:
                return
        self.trail.append((lat, lon))

    def recent_prearm_errors(self, window_s: float = 30.0) -> list[str]:
        now = time.time()
        return [s.text for s in self.statustext if now - s.t < window_s and "prearm" in s.text.lower()]

    def to_dict(self, trail_points: int = 300) -> dict:
        now = time.time()
        return {
            "link": self.link,
            "device": self.device,
            "heartbeat_age": self.heartbeat_age(now),
            "heartbeat": self.heartbeat_color(now),
            "firmware": self.firmware,
            "sysid": self.target_system,
            "armed": self.armed,
            "mode": self.mode,
            "prearm_ok": self.prearm_ok,
            "attitude": {"roll": self.roll, "pitch": self.pitch, "yaw": self.yaw},
            "position": {"lat": self.lat, "lon": self.lon, "alt_rel": self.alt_rel, "alt_msl": self.alt_msl,
                         "heading": self.heading, "groundspeed": self.groundspeed, "climb": self.climb},
            "throttle": self.throttle,
            "battery": {"voltage": self.battery_v, "current": self.battery_a, "remaining": self.battery_pct},
            "gps": {"fix_type": self.fix_type, "fix": FIX_NAMES.get(self.fix_type, str(self.fix_type)),
                    "satellites": self.satellites, "hdop": self.hdop},
            "home": {"lat": self.home_lat, "lon": self.home_lon, "alt": self.home_alt},
            "mission_seq": self.mission_seq,
            "servo": self.servo,
            "trail": list(self.trail)[-trail_points:],
        }


def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Jarak haversine dalam meter."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


distance_m = _dist_m
