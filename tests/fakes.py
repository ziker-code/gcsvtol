"""Drone palsu untuk unit test: meniru perilaku protokol parameter & misi ArduPilot tanpa SITL."""
from __future__ import annotations

import contextlib
import queue
import time

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from krti_gcs.connection.state import VehicleState
from krti_gcs.presets.diff import f32


class FakeDrone:
    """Implementasi ParamTransport + Link (misi) + RtcmSink."""

    def __init__(self, params: dict[str, float] | None = None):
        self.params: dict[str, float] = dict(params or {})
        self.hidden: dict[str, dict[str, float]] = {}  # enable_param -> params yang muncul setelah aktif
        self.reject: set[str] = set()                 # parameter yang tidak mau berubah
        self.armed = False
        self.firmware = "ArduCopter 4.6.3"
        self.reboots = 0
        self.set_calls: list[str] = []
        self.fetches = 0
        # misi
        self.target_system = 1
        self.target_component = 1
        self.mission: list = []
        self._incoming_count = 0
        self._incoming: dict[int, object] = {}
        self._subs: list[tuple[set[str], queue.Queue]] = []
        self.rtcm: list[tuple[int, bytes]] = []
        self.connected = True

    # ------------------------------------------------ ParamTransport
    def is_armed(self) -> bool:
        return self.armed

    def firmware_version(self) -> str | None:
        return self.firmware

    def _reveal(self) -> None:
        for enable, extra in self.hidden.items():
            if self.params.get(enable):
                for k, v in extra.items():
                    self.params.setdefault(k, v)

    def fetch_all_params(self, progress=None) -> dict[str, float]:
        self.fetches += 1
        self._reveal()
        if progress:
            progress(len(self.params), len(self.params))
        return dict(self.params)

    def set_param(self, name: str, value: float) -> float | None:
        self.set_calls.append(name)
        if name not in self.params:
            return None
        if name not in self.reject:
            self.params[name] = f32(value)
        return self.params[name]

    def reboot_and_wait(self) -> bool:
        self.reboots += 1
        self._reveal()
        return True

    # ------------------------------------------------ RtcmSink
    def send_rtcm(self, flags: int, data: bytes) -> None:
        self.rtcm.append((flags, data))

    # ------------------------------------------------ Link (misi)
    @contextlib.contextmanager
    def subscribe(self, types):
        q: queue.Queue = queue.Queue()
        entry = (set(types), q)
        self._subs.append(entry)
        try:
            yield q
        finally:
            self._subs.remove(entry)

    def _push(self, msg) -> None:
        for types, q in self._subs:
            if msg.get_type() in types:
                q.put(msg)

    def send(self, method: str, *args) -> None:
        mt = mavlink.MAV_MISSION_TYPE_MISSION
        if method == "mission_count_send":
            self._incoming_count = args[2]
            self._incoming = {}
            self._push(mavlink.MAVLink_mission_request_int_message(255, 190, 0, mt))
        elif method == "mission_item_int_send":
            (_ts, _tc, seq, frame, cmd, _cur, autoc, p1, p2, p3, p4, x, y, z, _mtype) = args
            self._incoming[seq] = mavlink.MAVLink_mission_item_int_message(
                255, 190, seq, frame, cmd, 0, autoc, p1, p2, p3, p4, x, y, f32(z), mt)
            if seq + 1 < self._incoming_count:
                self._push(mavlink.MAVLink_mission_request_int_message(255, 190, seq + 1, mt))
            else:
                self.mission = [self._incoming[i] for i in range(self._incoming_count)]
                self._push(mavlink.MAVLink_mission_ack_message(255, 190, mavlink.MAV_MISSION_ACCEPTED, mt))
        elif method == "mission_request_list_send":
            self._push(mavlink.MAVLink_mission_count_message(255, 190, len(self.mission), mt))
        elif method == "mission_request_int_send":
            seq = args[2]
            self._push(self.mission[seq])
        elif method == "mission_ack_send":
            pass
        else:
            raise AssertionError(f"metode tidak didukung fake: {method}")


class FakeConn(FakeDrone):
    """FakeDrone + atribut yang dipakai AppContext/API (pengganti ConnectionManager)."""

    def __init__(self, params=None):
        super().__init__(params)
        self.state = VehicleState(link="connected", last_heartbeat=time.time(), firmware=self.firmware)
        self._on_event = lambda e: None
        self.commands: list[tuple] = []
        self.cache: dict[str, float] = {}

    # ConnectionManager memakai .params untuk cache drone; FakeDrone juga memakai .params
    # sebagai isi drone sesungguhnya - di fake keduanya sama, cukup untuk tes API.
    def connect(self, device, baud=None):
        self.commands.append(("connect", device))

    def disconnect(self):
        pass

    def is_armed(self):
        return self.state.armed

    def arm(self, force=False):
        self.commands.append(("arm", force))
        self.state.armed = True

    def disarm(self, force=False):
        self.commands.append(("disarm", force))
        self.state.armed = False

    def set_mode(self, mode):
        self.commands.append(("mode", mode))
        self.state.mode = mode

    def takeoff(self, alt):
        self.commands.append(("takeoff", alt))

    def mission_start(self):
        self.commands.append(("mission_start",))

    def set_servo(self, ch, pwm):
        self.commands.append(("servo", ch, pwm))
        self.state.servo[ch] = pwm

    def gripper(self, gid, release):
        self.commands.append(("gripper", gid, release))
