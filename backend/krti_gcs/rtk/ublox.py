"""Perintah UBX untuk base u-blox M8P (Here+): survey-in, posisi tetap, aktifkan output RTCM (R-03, R-04)."""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass

from .rtcm import build_ubx

CLS_NAV, CLS_CFG = 0x01, 0x06
ID_NAV_SVIN, ID_CFG_TMODE3, ID_CFG_MSG = 0x3B, 0x71, 0x01

# Pesan RTCM3 yang diaktifkan di base (class 0xF5): 1005 posisi base, 1077 GPS MSM7,
# 1087 GLONASS MSM7, 1230 GLONASS bias.
RTCM_MSGS = {1005: 0x05, 1077: 0x4D, 1087: 0x57, 1230: 0xE6}


def cfg_msg_rate(msg_class: int, msg_id: int, rate: int) -> bytes:
    """UBX-CFG-MSG (bentuk 3 byte: rate untuk port saat ini)."""
    return build_ubx(CLS_CFG, ID_CFG_MSG, bytes([msg_class, msg_id, rate]))


def enable_rtcm_output() -> list[bytes]:
    msgs = [cfg_msg_rate(0xF5, mid, 1) for mid in RTCM_MSGS.values()]
    msgs.append(cfg_msg_rate(CLS_NAV, ID_NAV_SVIN, 1))  # progres survey-in tiap epoch
    return msgs


def tmode3_survey_in(min_duration_s: int, accuracy_limit_m: float) -> bytes:
    """UBX-CFG-TMODE3 mode 1 (survey-in)."""
    payload = struct.pack(
        "<BBHiiibbbBIII8x",
        0, 0, 1,            # version, reserved, flags (mode=1 survey-in)
        0, 0, 0,            # ecef x/y/z
        0, 0, 0, 0,         # HP, reserved
        0,                  # fixedPosAcc
        int(min_duration_s),
        int(accuracy_limit_m * 10000),  # 0.1 mm
    )
    return build_ubx(CLS_CFG, ID_CFG_TMODE3, payload)


def tmode3_fixed_ecef(x_m: float, y_m: float, z_m: float, accuracy_m: float = 0.02) -> bytes:
    """UBX-CFG-TMODE3 mode 2 (posisi tetap, ECEF) - untuk memakai ulang posisi base (R-04)."""
    def split(v_m: float) -> tuple[int, int]:
        cm = v_m * 100.0
        whole = int(math.trunc(cm))
        hp = int(round((cm - whole) * 100))  # 0.1 mm
        return whole, max(-99, min(99, hp))
    (xc, xh), (yc, yh), (zc, zh) = split(x_m), split(y_m), split(z_m)
    payload = struct.pack("<BBHiiibbbBIII8x", 0, 0, 2, xc, yc, zc, xh, yh, zh, 0,
                          int(accuracy_m * 10000), 0, 0)
    return build_ubx(CLS_CFG, ID_CFG_TMODE3, payload)


def tmode3_disable() -> bytes:
    return build_ubx(CLS_CFG, ID_CFG_TMODE3, struct.pack("<BBHiiibbbBIII8x", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))


@dataclass
class SurveyStatus:
    duration_s: int
    accuracy_m: float
    observations: int
    valid: bool
    active: bool
    ecef_m: tuple[float, float, float]

    def to_dict(self) -> dict:
        return {"duration_s": self.duration_s, "accuracy_m": self.accuracy_m, "observations": self.observations,
                "valid": self.valid, "active": self.active, "ecef_m": list(self.ecef_m)}


def parse_nav_svin(payload: bytes) -> SurveyStatus | None:
    if len(payload) < 40:
        return None
    (_ver, _r1, _r2, _r3, _itow, dur, mx, my, mz, hx, hy, hz, _r4, acc, obs, valid, active) = struct.unpack_from(
        "<BBBBIIiiibbbBIIBB", payload)
    ecef = ((mx + hx * 0.01) / 100.0, (my + hy * 0.01) / 100.0, (mz + hz * 0.01) / 100.0)
    return SurveyStatus(dur, acc / 10000.0, obs, bool(valid), bool(active), ecef)


def ecef_to_lla(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Konversi ECEF (m) → lat, lon (derajat), alt (m) WGS84."""
    a, e2 = 6378137.0, 6.69437999014e-3
    b = a * math.sqrt(1 - e2)
    ep2 = (a * a - b * b) / (b * b)
    p = math.hypot(x, y)
    th = math.atan2(a * z, b * p)
    lon = math.atan2(y, x)
    lat = math.atan2(z + ep2 * b * math.sin(th) ** 3, p - e2 * a * math.cos(th) ** 3)
    n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    alt = p / math.cos(lat) - n if p > 1e-6 else abs(z) - b
    return math.degrees(lat), math.degrees(lon), alt
