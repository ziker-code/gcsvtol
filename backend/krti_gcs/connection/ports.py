"""Deteksi port serial dan baudrate otomatis (PRD K-02)."""
from __future__ import annotations

from serial.tools import list_ports

# VID USB yang umum untuk flight controller ArduPilot.
KNOWN_VIDS = {
    0x2DAE: "CubePilot",
    0x1209: "ArduPilot (pid.codes)",
    0x26AC: "3D Robotics / PX4",
    0x0483: "STMicroelectronics",
}
KNOWN_WORDS = ("cube", "ardupilot", "px4", "fmu", "pixhawk", "here")

# Urutan baud yang dicoba. USB CDC tidak peduli baud; radio telemetri biasanya 57600.
BAUD_CANDIDATES = [115200, 57600, 921600, 460800]


def list_serial_ports() -> list[dict]:
    out = []
    for p in list_ports.comports():
        desc = f"{p.description or ''} {p.manufacturer or ''} {p.product or ''}".strip()
        score = 0
        if p.vid in KNOWN_VIDS:
            score += 2
        if any(w in desc.lower() for w in KNOWN_WORDS):
            score += 1
        out.append({
            "device": p.device,
            "description": desc,
            "vid": p.vid,
            "pid": p.pid,
            "vendor": KNOWN_VIDS.get(p.vid or -1),
            "likely_autopilot": score > 0,
            "score": score,
        })
    out.sort(key=lambda x: -x["score"])
    return out
