"""Builder misi: template KRTI, validasi, dan konversi ke item MAVLink (PRD 6.5, 6.6).

CATATAN PENTING tentang urutan perintah DO di ArduPilot:
perintah DO_* yang diletakkan SETELAH sebuah perintah NAV dijalankan saat NAV tersebut DIMULAI
(bukan saat selesai). Karena itu:
- DO_CHANGE_SPEED diletakkan tepat setelah NAV tujuan → berlaku untuk leg menuju titik itu.
- Drop dibuat sebagai 3 NAV_WAYPOINT di titik target yang sama:
      NAV_WAYPOINT target (hold = hover_before_s)       ← datang & stabil
      NAV_WAYPOINT target (hold = hold_open_s)
      DO_SET_SERVO buka                                  ← jalan setelah hover selesai
      NAV_WAYPOINT target (hold = 0)
      DO_SET_SERVO tutup                                 ← jalan setelah servo terbuka hold_open_s
  Perilaku ini WAJIB diverifikasi di SITL (kriteria penerimaan M-03) sebelum dipakai terbang.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from ..connection.state import distance_m
from ..presets.models import DropConfig, MissionLimits
from .models import Mission, MissionItem, RawItem

FRAME_REL = mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
FRAME_MISSION = mavlink.MAV_FRAME_MISSION


@dataclass
class MissionIssue:
    level: str  # error | warning
    index: int | None
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def krti_template(
    waypoints_before: list[tuple[float, float]],
    target: tuple[float, float],
    waypoints_after: list[tuple[float, float]],
    alt: float,
    speed: float | None,
    end: str = "rtl",
) -> Mission:
    """Template KRTI (M-05): Takeoff → WP1..n → Drop di target → WP berikutnya → Land/RTL."""
    items = [MissionItem(kind="takeoff", alt=alt, label="Takeoff")]
    for i, (la, lo) in enumerate(waypoints_before, 1):
        items.append(MissionItem(kind="waypoint", lat=la, lon=lo, alt=alt, speed=speed, label=f"WP{i}"))
    items.append(MissionItem(kind="drop", lat=target[0], lon=target[1], alt=alt, speed=speed, label="Drop P3K"))
    for i, (la, lo) in enumerate(waypoints_after, len(waypoints_before) + 1):
        items.append(MissionItem(kind="waypoint", lat=la, lon=lo, alt=alt, speed=speed, label=f"WP{i}"))
    items.append(MissionItem(kind="land" if end == "land" else "rtl", alt=0, label=end.upper()))
    return Mission(name="template-krti", items=items)


def validate_mission(
    mission: Mission,
    limits: MissionLimits,
    home: tuple[float, float] | None = None,
    drop: DropConfig | None = None,
) -> list[MissionIssue]:
    """Validasi sebelum upload (PRD 6.5): geofence, batas ketinggian, jarak antar-waypoint wajar."""
    issues: list[MissionIssue] = []
    items = mission.items
    if not items:
        return [MissionIssue("error", None, "misi kosong")]
    if items[0].kind != "takeoff":
        issues.append(MissionIssue("warning", 0, "item pertama sebaiknya Takeoff"))
    if items[-1].kind not in ("land", "rtl"):
        issues.append(MissionIssue("warning", len(items) - 1, "misi sebaiknya diakhiri Land atau RTL"))
    if any(i.kind == "drop" for i in items) and drop is None:
        issues.append(MissionIssue("error", None, "misi memuat drop tetapi konfigurasi drop tidak ada di preset Misi"))

    ref = home
    prev: MissionItem | None = None
    for idx, it in enumerate(items):
        if it.kind in ("takeoff", "waypoint", "drop"):
            if not (limits.min_alt_m <= it.alt <= limits.max_alt_m):
                issues.append(MissionIssue("error", idx,
                                           f"ketinggian {it.alt:g} m di luar batas {limits.min_alt_m:g}-{limits.max_alt_m:g} m"))
        if it.kind in ("waypoint", "drop"):
            if not it.has_position:
                issues.append(MissionIssue("error", idx, "waypoint tanpa koordinat"))
                continue
            if ref is None:
                ref = (it.lat, it.lon)
            if limits.fence_radius_m:
                d = distance_m(ref[0], ref[1], it.lat, it.lon)
                if d > limits.fence_radius_m:
                    issues.append(MissionIssue("error", idx,
                                               f"di luar geofence: {d:.0f} m dari home (maks {limits.fence_radius_m:g} m)"))
            if prev is not None and prev.has_position:
                leg = distance_m(prev.lat, prev.lon, it.lat, it.lon)
                if leg > limits.max_leg_m:
                    issues.append(MissionIssue("error", idx, f"jarak dari titik sebelumnya {leg:.0f} m > {limits.max_leg_m:g} m"))
                elif leg < limits.min_leg_m:
                    issues.append(MissionIssue("warning", idx, f"jarak dari titik sebelumnya hanya {leg:.1f} m"))
            prev = it
    return issues


def _nav_wp(it: MissionItem, idx: int, hold: float, note: str = "") -> RawItem:
    return RawItem(command=mavlink.MAV_CMD_NAV_WAYPOINT, frame=FRAME_REL, param1=hold,
                   x=int(round(it.lat * 1e7)), y=int(round(it.lon * 1e7)), z=it.alt, source=idx, note=note)


def _speed(it: MissionItem, idx: int) -> RawItem:
    return RawItem(command=mavlink.MAV_CMD_DO_CHANGE_SPEED, frame=FRAME_MISSION,
                   param1=1, param2=float(it.speed), param3=-1, source=idx, note=f"kecepatan {it.speed:g} m/s")


def _drop_do(drop: DropConfig, open_: bool, idx: int) -> RawItem:
    if drop.method == "gripper":
        return RawItem(command=mavlink.MAV_CMD_DO_GRIPPER, frame=FRAME_MISSION,
                       param1=drop.gripper_id, param2=0 if open_ else 1, source=idx,
                       note="gripper lepas" if open_ else "gripper tahan")
    return RawItem(command=mavlink.MAV_CMD_DO_SET_SERVO, frame=FRAME_MISSION,
                   param1=drop.servo_channel, param2=drop.pwm_open if open_ else drop.pwm_close, source=idx,
                   note="servo BUKA (drop)" if open_ else "servo TUTUP")


def build_items(mission: Mission, drop: DropConfig | None) -> list[RawItem]:
    """Ubah Mission menjadi daftar item MAVLink (tanpa item home seq 0)."""
    out: list[RawItem] = []
    for idx, it in enumerate(mission.items):
        if it.kind == "takeoff":
            out.append(RawItem(command=mavlink.MAV_CMD_NAV_TAKEOFF, frame=FRAME_REL, z=it.alt, source=idx,
                               note="takeoff"))
            if it.speed:
                out.append(_speed(it, idx))
        elif it.kind == "waypoint":
            out.append(_nav_wp(it, idx, it.hold_s, it.label))
            if it.speed:
                out.append(_speed(it, idx))
        elif it.kind == "drop":
            if drop is None:
                raise ValueError("konfigurasi drop tidak ada di preset")
            out.append(_nav_wp(it, idx, max(it.hold_s, drop.hover_before_s), "menuju target drop + hover"))
            if it.speed:
                out.append(_speed(it, idx))
            out.append(_nav_wp(it, idx, drop.hold_open_s, "tahan di target"))
            out.append(_drop_do(drop, True, idx))
            out.append(_nav_wp(it, idx, 0, "selesai drop"))
            out.append(_drop_do(drop, False, idx))
        elif it.kind == "land":
            lat = int(round(it.lat * 1e7)) if it.has_position else 0
            lon = int(round(it.lon * 1e7)) if it.has_position else 0
            out.append(RawItem(command=mavlink.MAV_CMD_NAV_LAND, frame=FRAME_REL, x=lat, y=lon, source=idx,
                               note="land"))
        elif it.kind == "rtl":
            out.append(RawItem(command=mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH, frame=FRAME_REL, source=idx,
                               note="RTL"))
    return out


COMMAND_NAMES = {
    mavlink.MAV_CMD_NAV_WAYPOINT: "WAYPOINT",
    mavlink.MAV_CMD_NAV_TAKEOFF: "TAKEOFF",
    mavlink.MAV_CMD_NAV_LAND: "LAND",
    mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH: "RTL",
    mavlink.MAV_CMD_DO_SET_SERVO: "DO_SET_SERVO",
    mavlink.MAV_CMD_DO_GRIPPER: "DO_GRIPPER",
    mavlink.MAV_CMD_DO_CHANGE_SPEED: "DO_CHANGE_SPEED",
    mavlink.MAV_CMD_NAV_DELAY: "DELAY",
}


def describe(items: list[RawItem]) -> list[dict]:
    return [{"seq": i + 1, "command": COMMAND_NAMES.get(r.command, str(r.command)), **r.model_dump()}
            for i, r in enumerate(items)]
