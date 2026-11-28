"""AppContext: memegang semua objek layanan backend (satu instance per proses)."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

from ..config import Settings
from ..connection.manager import ConnectionManager
from ..logs.flight import FlightRecorder
from ..logs.session import SessionLog
from ..mission.models import Mission, RawItem
from ..presets.history import History
from ..presets.models import MergedPreset
from ..presets.service import PresetService
from ..presets.store import PresetError, PresetStore
from ..rtk.relay import RtkRelay
from ..safety.checklist import CheckItem, DropStatus, MissionStatus, evaluate
from ..safety.confirm import ConfirmTokens
from .hub import Hub


@dataclass
class UploadJob:
    id: str
    profile: str
    status: str = "running"  # running | done | error
    events: list[dict] = field(default_factory=list)
    report: dict | None = None
    error: str | None = None
    started: float = field(default_factory=time.time)


class AppContext:
    def __init__(self, settings: Settings, conn: ConnectionManager | None = None):
        self.settings = settings
        self.hub = Hub()
        self.log = SessionLog(settings.logs_dir)
        self.conn = conn or ConnectionManager(on_event=self._on_conn_event)
        if conn is not None:
            conn._on_event = self._on_conn_event  # noqa: SLF001
        self.store = PresetStore.load(settings.presets_dir)
        self.presets = PresetService(self.store, settings.default_firmware)
        self.history = History(settings.history_dir)
        self.rtk = RtkRelay(self.conn, settings.history_dir / "rtk_base.json", on_event=self.hub.publish)
        self.tokens = ConfirmTokens()
        self.active_profile: str | None = next(iter(self.store.profiles), None)
        self.no_rtk_mode = False
        self.mission_status = MissionStatus()
        self.planned_mission: Mission | None = None
        self.planned_items: list[RawItem] = []
        self.drop_status = DropStatus()
        self.jobs: dict[str, UploadJob] = {}
        self.busy = threading.Lock()  # satu operasi berat (upload/misi) dalam satu waktu
        self._checklist_cache: tuple[float, list[CheckItem]] = (0.0, [])
        self._merged_cache: tuple[str | None, str | None, MergedPreset | None] = (None, None, None)
        self.recorder = FlightRecorder(self.event)
        self._rec_stop = threading.Event()
        self._rec_lock = threading.Lock()
        self._rec_thread: threading.Thread | None = None

    # ------------------------------------------------------------------ perekam penerbangan (L-02)
    def start_recorder(self, hz: float = 4.0) -> None:
        if self._rec_thread and self._rec_thread.is_alive():
            return
        self._rec_stop.clear()

        def loop() -> None:
            while not self._rec_stop.wait(1.0 / hz):
                self.record_tick()
        self._rec_thread = threading.Thread(target=loop, name="flight-recorder", daemon=True)
        self._rec_thread.start()

    def stop_recorder(self) -> None:
        self._rec_stop.set()

    def record_tick(self) -> None:
        try:
            m = self.merged_active()
            with self._rec_lock:
                self.recorder.tick(self.conn.state, m.gcs.drop if m else None)
        except Exception:  # noqa: BLE001 - perekam tidak boleh menjatuhkan aplikasi
            import logging
            logging.getLogger("krti.recorder").exception("recorder error")

    # ------------------------------------------------------------------ event
    def _on_conn_event(self, ev: dict) -> None:
        if ev.get("type") == "statustext":
            self.log.write("statustext", severity=ev.get("severity"), text=ev.get("text"))
        elif ev.get("type") == "link":
            self.log.write("link", link=ev.get("link"), device=ev.get("device"), error=ev.get("error"))
        self.hub.publish(ev)

    def event(self, kind: str, **data) -> dict:
        entry = self.log.write(kind, **data)
        self.hub.publish({"type": "log", "entry": entry})
        return entry

    # ------------------------------------------------------------------ preset aktif
    def merged_active(self) -> MergedPreset | None:
        if not self.active_profile:
            return None
        fw = self.conn.state.firmware
        key = (self.active_profile, fw)
        if self._merged_cache[:2] == key and self._merged_cache[2] is not None:
            return self._merged_cache[2]
        try:
            merged = self.presets.assemble(self.active_profile, fw).merged
        except PresetError:
            return None
        self._merged_cache = (key[0], key[1], merged)
        return merged

    def invalidate_presets(self) -> None:
        self.store.reload()
        self._merged_cache = (None, None, None)

    # ------------------------------------------------------------------ checklist
    def checklist(self, max_age: float = 1.0) -> list[CheckItem]:
        t, items = self._checklist_cache
        if time.time() - t < max_age and items:
            return items
        items = evaluate(self.conn.state, self.conn.params, self.merged_active(), self.store.denylist,
                         self.mission_status, self.drop_status, self.no_rtk_mode)
        self._checklist_cache = (time.time(), items)
        return items

    # ------------------------------------------------------------------ snapshot WS
    def snapshot(self) -> dict:
        rtk = self.rtk.status()
        rtk.pop("saved_base", None)
        return {
            "type": "telemetry",
            "vehicle": self.conn.state.to_dict(),
            "rtk": rtk,
            "checklist": [c.to_dict() for c in self.checklist()],
            "mission": vars(self.mission_status),
            "drop": {"tested": self.drop_status.tested, "last_pwm": self.drop_status.last_pwm},
            "active_profile": self.active_profile,
            "no_rtk_mode": self.no_rtk_mode,
            "params_loaded": len(self.conn.params),
            "busy": self.busy.locked(),
        }

    def new_job(self, profile: str) -> UploadJob:
        job = UploadJob(id=uuid.uuid4().hex[:10], profile=profile)
        self.jobs[job.id] = job
        return job
