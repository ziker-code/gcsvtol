"""Perekam penerbangan untuk ringkasan log riset (PRD L-02).

Log sesi (L-01) hanya berisi perintah dari GCS. Supaya ringkasan penerbangan lengkap - termasuk
arm dari RC dan drop otomatis dari misi AUTO - perekam ini membaca VehicleState secara berkala
(dipanggil ~4 Hz) dan menulis event ke log sesi:

- ``flight_start`` / ``flight_end``  : transisi armed (dari mana pun asalnya)
- ``telem``                          : sampel telemetri tiap ``telem_every_s`` selama armed
- ``mode_change``                    : mode terbang berubah
- ``drop_detected``                  : output servo drop berubah ke PWM buka (drop manual MAUPUN AUTO)

Logika murni (tanpa thread) agar mudah dites; thread pemanggilnya ada di AppContext.
"""
from __future__ import annotations

import time
from typing import Callable

from ..connection.state import VehicleState
from ..presets.models import DropConfig

Writer = Callable[..., dict]

PWM_TOLERANCE = 50


def _pos(s: VehicleState) -> dict:
    return {"lat": s.lat, "lon": s.lon, "alt_rel": round(s.alt_rel, 2)}


def _sample(s: VehicleState) -> dict:
    return {
        **_pos(s),
        "mode": s.mode,
        "gs": round(s.groundspeed, 2),
        "climb": round(s.climb, 2),
        "batt_v": s.battery_v,
        "batt_a": s.battery_a,
        "batt_pct": s.battery_pct,
        "fix": s.fix_type,
        "sats": s.satellites,
        "hdop": s.hdop,
        "wp": s.mission_seq,
    }


class FlightRecorder:
    def __init__(self, write: Writer, telem_every_s: float = 2.0):
        self.write = write
        self.telem_every_s = telem_every_s
        self.armed = False
        self.mode: str | None = None
        self.drop_open = False
        self.flight_no = 0
        self._last_telem = 0.0

    def tick(self, s: VehicleState, drop: DropConfig | None = None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if s.link != "connected":
            return

        if s.armed and not self.armed:
            self.flight_no += 1
            self.write("flight_start", flight=self.flight_no, **_sample(s))
            self._last_telem = now
        elif not s.armed and self.armed:
            self.write("flight_end", flight=self.flight_no, **_sample(s))
        self.armed = s.armed

        if s.mode and s.mode != "-" and s.mode != self.mode:
            if self.mode is not None:
                self.write("mode_change", old=self.mode, mode=s.mode, armed=s.armed, **_pos(s))
            self.mode = s.mode

        if s.armed and now - self._last_telem >= self.telem_every_s:
            self.write("telem", flight=self.flight_no, **_sample(s))
            self._last_telem = now

        if drop and drop.method == "servo":
            pwm = s.servo.get(drop.servo_channel)
            if pwm is not None:
                is_open = abs(pwm - drop.pwm_open) <= PWM_TOLERANCE
                if is_open and not self.drop_open:
                    self.write("drop_detected", flight=self.flight_no if s.armed else None, channel=drop.servo_channel,
                               pwm=pwm, armed=s.armed, **_sample(s))
                self.drop_open = is_open
