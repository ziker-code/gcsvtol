"""Relay koreksi RTK: base Here+ (USB) → GPS_RTCM_DATA → drone (PRD R-02, R-03, R-04, 6.4).

RTCM dikirim lewat ConnectionManager sehingga hanya satu proses yang membuka port drone.
Statistik yang dihitung di backend: umur koreksi, throughput (B/s), jumlah pesan per tipe,
progres survey-in.
"""
from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Callable, Protocol

import serial

from .rtcm import RtcmFragmenter, StreamSplitter, UbxMessage, rtcm_message_type
from .ublox import (
    CLS_NAV, ID_NAV_SVIN, SurveyStatus, ecef_to_lla, enable_rtcm_output, parse_nav_svin,
    tmode3_fixed_ecef, tmode3_survey_in,
)

log = logging.getLogger("krti.rtk")


class RtcmSink(Protocol):
    connected: bool

    def send_rtcm(self, flags: int, data: bytes) -> None: ...


class RtkRelay:
    def __init__(self, sink: RtcmSink, base_file: Path, on_event: Callable[[dict], None] | None = None):
        self.sink = sink
        self.base_file = base_file
        self._on_event = on_event or (lambda e: None)
        self._ser: serial.Serial | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wlock = threading.Lock()
        self.reset_stats()

    def reset_stats(self) -> None:
        self.port: str | None = None
        self.running = False
        self.error: str | None = None
        self.bytes_total = 0
        self.frames_total = 0
        self.frames_sent = 0
        self.send_errors = 0
        self.last_rtcm: float = 0.0
        self.types: Counter = Counter()
        self._window: deque[tuple[float, int]] = deque()
        self.survey: SurveyStatus | None = None
        self.splitter = StreamSplitter()
        self.fragmenter = RtcmFragmenter()

    # ---------------------------------------------------------------- kontrol
    def start(self, port: str, baud: int = 115200, configure: bool = True) -> None:
        self.stop()
        self.reset_stats()
        self._ser = serial.Serial(port, baud, timeout=0.2)
        self.port = port
        self.running = True
        self._stop.clear()
        if configure:
            for m in enable_rtcm_output():
                self.write(m)
        self._thread = threading.Thread(target=self._run, name="rtk-relay", daemon=True)
        self._thread.start()
        self._emit()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._thread = None
        if self._ser:
            with contextlib.suppress(Exception):
                self._ser.close()
        self._ser = None
        if self.running:
            self.running = False
            self._emit()

    def write(self, data: bytes) -> None:
        with self._wlock:
            if not self._ser:
                raise RuntimeError("base RTK belum terhubung")
            self._ser.write(data)

    def start_survey(self, min_duration_s: int, accuracy_m: float) -> None:
        """Survey-in base (R-03): base mengukur posisinya sendiri sampai durasi & akurasi tercapai."""
        self.write(tmode3_survey_in(min_duration_s, accuracy_m))

    def use_fixed_position(self, ecef: tuple[float, float, float] | None = None) -> dict:
        """Pakai ulang posisi base tetap (R-04). Tanpa argumen → posisi tersimpan terakhir."""
        if ecef is None:
            saved = self.load_base()
            if not saved:
                raise RuntimeError("belum ada posisi base tersimpan")
            ecef = tuple(saved["ecef_m"])
        self.write(tmode3_fixed_ecef(*ecef))
        return {"ecef_m": list(ecef)}

    def save_base(self) -> dict:
        if not self.survey or not self.survey.valid:
            raise RuntimeError("survey-in belum valid - belum bisa disimpan")
        lat, lon, alt = ecef_to_lla(*self.survey.ecef_m)
        data = {"ecef_m": list(self.survey.ecef_m), "lat": lat, "lon": lon, "alt": alt,
                "accuracy_m": self.survey.accuracy_m, "saved": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.base_file.parent.mkdir(parents=True, exist_ok=True)
        self.base_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return data

    def load_base(self) -> dict | None:
        if not self.base_file.exists():
            return None
        return json.loads(self.base_file.read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- loop
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._ser.read(1024) if self._ser else b""
            except Exception as e:  # USB base dicabut
                self.error = f"base terputus: {e}"
                log.warning(self.error)
                self.running = False
                self._emit()
                return
            if data:
                self.process(data)

    def process(self, data: bytes) -> None:
        """Proses byte dari base (dipisah agar bisa dites tanpa serial)."""
        for item in self.splitter.feed(data):
            if isinstance(item, UbxMessage):
                if item.cls == CLS_NAV and item.id == ID_NAV_SVIN:
                    self.survey = parse_nav_svin(item.payload)
                continue
            now = time.time()
            self.frames_total += 1
            self.bytes_total += len(item)
            self.types[rtcm_message_type(item)] += 1
            self._window.append((now, len(item)))
            self.last_rtcm = now
            if not getattr(self.sink, "connected", False):
                continue
            try:
                for flags, chunk in self.fragmenter.fragment(item):
                    self.sink.send_rtcm(flags, chunk)
                self.frames_sent += 1
            except Exception as e:
                self.send_errors += 1
                log.debug("gagal kirim RTCM: %s", e)

    # ---------------------------------------------------------------- status
    def throughput(self, window_s: float = 5.0) -> float:
        now = time.time()
        while self._window and now - self._window[0][0] > window_s:
            self._window.popleft()
        return sum(n for _, n in self._window) / window_s

    def correction_age(self) -> float | None:
        return time.time() - self.last_rtcm if self.last_rtcm else None

    def status(self) -> dict:
        return {
            "running": self.running,
            "port": self.port,
            "error": self.error,
            "bytes_total": self.bytes_total,
            "frames_total": self.frames_total,
            "frames_sent": self.frames_sent,
            "send_errors": self.send_errors,
            "crc_errors": self.splitter.crc_errors,
            "dropped_too_big": self.fragmenter.dropped,
            "throughput_bps": round(self.throughput(), 1),
            "correction_age_s": self.correction_age(),
            "types": {str(k): v for k, v in sorted(self.types.items())},
            "survey": self.survey.to_dict() if self.survey else None,
            "saved_base": self.load_base(),
        }

    def _emit(self) -> None:
        with contextlib.suppress(Exception):
            self._on_event({"type": "rtk", "status": self.status()})
