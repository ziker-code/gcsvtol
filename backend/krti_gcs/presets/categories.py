"""Pengelompokan parameter per kategori untuk tampilan diff (PRD P-03)."""
from __future__ import annotations

# Urutan penting: prefix yang lebih spesifik ditaruh lebih dulu.
_RULES: list[tuple[str, str]] = [
    ("INS_HNTCH", "Filter & Notch"),
    ("INS_HNTC2", "Filter & Notch"),
    ("INS_GYRO_FILTER", "Filter & Notch"),
    ("INS_ACCEL_FILTER", "Filter & Notch"),
    ("ATC_", "PID & Kontrol Attitude"),
    ("PSC_", "PID & Kontrol Posisi"),
    ("FRAME_", "Frame & Motor"),
    ("MOT_", "Frame & Motor"),
    ("FS_", "Failsafe"),
    ("BATT_FS", "Failsafe"),
    ("FENCE_", "Geofence"),
    ("BATT", "Baterai"),
    ("GPS", "GPS & RTK"),
    ("EK3_", "EKF"),
    ("AHRS_", "EKF"),
    ("CAN_", "CAN"),
    ("SERIAL", "Serial & Radio"),
    ("RC_", "Serial & Radio"),
    ("RSSI_", "Serial & Radio"),
    ("RCMAP_", "Serial & Radio"),
    ("SERVO", "Servo & Payload"),
    ("GRIP_", "Servo & Payload"),
    ("WPNAV_", "Navigasi & Misi"),
    ("WP_", "Navigasi & Misi"),
    ("RTL_", "Navigasi & Misi"),
    ("LAND_", "Navigasi & Misi"),
    ("LOIT_", "Navigasi & Misi"),
    ("PILOT_", "Navigasi & Misi"),
    ("ANGLE_MAX", "Frame & Motor"),
    ("FLTMODE", "Mode Terbang"),
    ("LOG_", "Logging"),
    ("ARMING_", "Arming"),
    ("SYSID_", "Sistem"),
    ("BRD_", "Sistem"),
    ("NTF_", "Sistem"),
]


def category_of(name: str) -> str:
    for prefix, cat in _RULES:
        if name.startswith(prefix):
            return cat
    return "Lainnya"
