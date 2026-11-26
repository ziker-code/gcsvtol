"""Checklist pra-terbang otomatis (PRD G-04, 6.3).

Semua item harus hijau sebelum Arm diizinkan (override hanya dengan konfirmasi ganda):
1. Parameter drone cocok dengan preset profil (tidak ada diff)
2. GPS: RTK Fixed, atau minimal 3D fix jika mode tanpa RTK dipilih
3. Tegangan baterai di atas ambang preset
4. Failsafe RC, baterai, dan GCS aktif
5. Misi terunggah & jumlah item cocok dengan rencana
6. Servo drop sudah diuji dan dalam posisi tertutup
7. Tidak ada pesan pre-arm error dari ArduPilot
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..connection.state import FIX_NAMES, VehicleState
from ..presets.denylist import Denylist
from ..presets.diff import compute_diff
from ..presets.models import MergedPreset


@dataclass
class MissionStatus:
    planned_count: int = 0
    uploaded_count: int = 0
    verified: bool = False
    name: str = ""


@dataclass
class DropStatus:
    tested: bool = False
    test_opened: bool = False
    last_pwm: int | None = None
    events: list[dict] = field(default_factory=list)


@dataclass
class CheckItem:
    id: str
    label: str
    ok: bool
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


def evaluate(
    state: VehicleState,
    drone_params: dict[str, float],
    merged: MergedPreset | None,
    denylist: Denylist,
    mission: MissionStatus,
    drop: DropStatus,
    no_rtk_mode: bool = False,
) -> list[CheckItem]:
    items: list[CheckItem] = []
    gcs = merged.gcs if merged else None

    # 1. parameter cocok preset
    if merged is None:
        items.append(CheckItem("params", "Parameter cocok dengan preset", False, "belum memilih profil"))
    elif not drone_params:
        items.append(CheckItem("params", "Parameter cocok dengan preset", False, "parameter drone belum diunduh"))
    else:
        rows = [r for r in compute_diff(merged, drone_params, denylist) if r.action in ("change", "unknown")]
        items.append(CheckItem("params", "Parameter cocok dengan preset", not rows,
                               "tidak ada diff" if not rows else
                               f"{len(rows)} beda: " + ", ".join(r.name for r in rows[:5])))

    # 2. GPS / RTK
    need_rtk = bool(gcs and gcs.require_rtk) and not no_rtk_mode
    fix = state.fix_type
    gps_ok = fix >= 6 if need_rtk else fix >= 3
    items.append(CheckItem("gps", "GPS RTK Fixed" if need_rtk else "GPS minimal 3D fix", gps_ok,
                           f"{FIX_NAMES.get(fix, fix)}, {state.satellites} satelit"
                           + (f", HDOP {state.hdop:.2f}" if state.hdop is not None else "")))

    # 3. baterai
    min_v = gcs.min_battery_v if gcs else None
    if min_v is None:
        items.append(CheckItem("battery", "Tegangan baterai", False, "ambang min_battery_v belum diatur di preset"))
    elif state.battery_v is None:
        items.append(CheckItem("battery", "Tegangan baterai", False, "tegangan belum terbaca"))
    else:
        items.append(CheckItem("battery", f"Baterai >= {min_v:g} V", state.battery_v >= min_v,
                               f"{state.battery_v:.2f} V"))

    # 4. failsafe
    fs = {"FS_THR_ENABLE": "RC", "BATT_FS_LOW_ACT": "baterai", "FS_GCS_ENABLE": "GCS"}
    off = [label for name, label in fs.items() if not drone_params.get(name)]
    items.append(CheckItem("failsafe", "Failsafe RC, baterai, GCS aktif", not off and bool(drone_params),
                           "semua aktif" if not off else "tidak aktif: " + ", ".join(off)))

    # 5. misi
    m_ok = mission.verified and mission.planned_count > 0 and mission.uploaded_count == mission.planned_count
    items.append(CheckItem("mission", "Misi terunggah & terverifikasi", m_ok,
                           f"{mission.uploaded_count}/{mission.planned_count} item"
                           + (" (terverifikasi)" if mission.verified else " (belum diverifikasi)")))

    # 6. servo drop
    dcfg = gcs.drop if gcs else None
    if dcfg is None:
        items.append(CheckItem("drop", "Servo drop diuji & tertutup", False, "konfigurasi drop tidak ada di preset"))
    else:
        out = state.servo.get(dcfg.servo_channel)
        pwm = out if out else drop.last_pwm
        closed = pwm is not None and abs(pwm - dcfg.pwm_close) <= 50
        if dcfg.method == "gripper":
            closed = drop.last_pwm is None or drop.last_pwm == 1
        items.append(CheckItem("drop", "Servo drop diuji & tertutup", drop.tested and closed,
                               ("sudah diuji" if drop.tested else "belum diuji") + f", PWM sekarang {pwm or '-'}"))

    # 7. pre-arm
    errs = state.recent_prearm_errors()
    pre_ok = not errs and state.prearm_ok is not False
    items.append(CheckItem("prearm", "Tidak ada pre-arm error", pre_ok,
                           "bersih" if pre_ok else (errs[-1] if errs else "flag pre-arm ArduPilot belum lulus")))
    return items


def all_ok(items: list[CheckItem]) -> bool:
    return all(i.ok for i in items)
