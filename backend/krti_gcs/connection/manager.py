"""ConnectionManager - satu-satunya pemilik koneksi MAVLink ke drone (PRD 6.2, 7).

Tanggung jawab:
- Buka koneksi serial USB / UDP / TCP (K-01), deteksi port & baud otomatis (K-02).
- Thread pembaca: update VehicleState, cache parameter, teruskan pesan ke subscriber.
- Thread heartbeat GCS 1 Hz (agar failsafe GCS ArduPilot berfungsi).
- Reconnect otomatis jika koneksi putus tanpa restart aplikasi (PRD 8 - Keandalan).
- Minta laju stream tetap (attitude 10 Hz, posisi 5 Hz, status 1-2 Hz).
- Protokol parameter (fetch semua, set + read-back) dan reboot → dipakai Preset Uploader.
- Kirim perintah COMMAND_LONG dengan menunggu COMMAND_ACK.
- Pintu tunggal untuk RTK relay (GPS_RTCM_DATA) sehingga hanya satu proses membuka port drone.

String perangkat:
    auto                     → deteksi port serial + baud otomatis
    COM5  /dev/ttyACM0       → serial USB (baud opsional)
    udp:0.0.0.0:14550        → UDP listen (ESP32-C3 / SITL)
    udpout:192.168.4.1:14550 → UDP kirim ke alamat
    tcp:127.0.0.1:5760       → TCP (SITL / bridge Wi-Fi)
"""
from __future__ import annotations

import os

os.environ.setdefault("MAVLINK20", "1")

import contextlib
import logging
import queue
import re
import threading
import time
from typing import Callable, Iterator

from pymavlink import mavutil
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from ..config import STREAM_RATES_HZ
from ..presets.uploader import TransportError
from .ports import BAUD_CANDIDATES, list_serial_ports
from .state import StatusText, VehicleState

log = logging.getLogger("krti.connection")

EventFn = Callable[[dict], None]
_FW_RE = re.compile(r"(ArduCopter|ArduPlane|ArduRover|ArduSub)\s+V?(\d+\.\d+\.\d+)", re.I)


class CommandError(Exception):
    pass


class ConnectionManager:
    def __init__(self, on_event: EventFn | None = None):
        self.state = VehicleState()
        self.params: dict[str, float] = {}
        self.param_types: dict[str, int] = {}
        self.param_count: int | None = None
        self._on_event = on_event or (lambda e: None)
        self._m: mavutil.mavfile | None = None
        self._device: str | None = None
        self._baud: int | None = None
        self._stop = threading.Event()
        self._reader: threading.Thread | None = None
        self._hb_thread: threading.Thread | None = None
        self._send_lock = threading.RLock()
        self._subs_lock = threading.Lock()
        self._subs: list[tuple[set[str], queue.Queue]] = []
        self._need_streams = True
        self._raw_listeners: list[Callable[[object], None]] = []

    # ------------------------------------------------------------------ koneksi
    @property
    def connected(self) -> bool:
        return self.state.link == "connected"

    @property
    def target_system(self) -> int:
        return self.state.target_system

    @property
    def target_component(self) -> int:
        return self.state.target_component

    def connect(self, device: str, baud: int | None = None) -> None:
        self.disconnect()
        self._device, self._baud = device, baud
        self._stop.clear()
        self.state = VehicleState(link="connecting", device=device)
        self.params.clear()
        self.param_types.clear()
        self._reader = threading.Thread(target=self._run, name="mav-reader", daemon=True)
        self._reader.start()
        self._hb_thread = threading.Thread(target=self._gcs_heartbeat, name="mav-heartbeat", daemon=True)
        self._hb_thread.start()
        self._emit_link()

    def disconnect(self) -> None:
        self._stop.set()
        for t in (self._reader, self._hb_thread):
            if t and t.is_alive() and t is not threading.current_thread():
                t.join(timeout=3)
        self._reader = self._hb_thread = None
        self._close()
        if self.state.link != "disconnected":
            self.state.link = "disconnected"
            self._emit_link()

    def wait_connected(self, timeout: float = 10.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.connected:
                return True
            time.sleep(0.1)
        return False

    def _close(self) -> None:
        with self._send_lock:
            if self._m is not None:
                with contextlib.suppress(Exception):
                    self._m.close()
            self._m = None

    def _open(self) -> mavutil.mavfile:
        dev = self._device or "auto"
        if dev == "auto":
            return self._autodetect()
        kw = {"source_system": 255, "source_component": 190}
        if self._baud and not dev.startswith(("udp", "tcp")):
            kw["baud"] = self._baud
        elif not dev.startswith(("udp", "tcp")):
            kw["baud"] = 115200
        m = mavutil.mavlink_connection(dev, **kw)
        _fix_windows_udp(m)
        return m

    def _autodetect(self) -> mavutil.mavfile:
        ports = list_serial_ports()
        if not ports:
            raise ConnectionError("Tidak ada port serial terdeteksi")
        for p in ports:
            bauds = [self._baud] if self._baud else BAUD_CANDIDATES
            for baud in bauds:
                if self._stop.is_set():
                    raise ConnectionError("dibatalkan")
                try:
                    m = mavutil.mavlink_connection(p["device"], baud=baud, source_system=255, source_component=190)
                except Exception as e:  # port sibuk dll.
                    log.debug("buka %s gagal: %s", p["device"], e)
                    break
                hb = m.wait_heartbeat(timeout=3)
                if hb is not None:
                    log.info("Terdeteksi autopilot di %s @ %s", p["device"], baud)
                    self.state.device = f"{p['device']}@{baud}"
                    return m
                m.close()
        raise ConnectionError("Tidak ada heartbeat di port serial manapun")

    def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            if self._m is None:
                try:
                    m = self._open()
                    with self._send_lock:
                        self._m = m
                    self._need_streams = True
                    backoff = 1.0
                    log.info("Port terbuka: %s", self._device)
                except Exception as e:
                    self.state.link = "connecting" if not self.state.last_heartbeat else "lost"
                    self._emit({"type": "link", "link": self.state.link, "error": str(e)})
                    self._stop.wait(backoff)
                    backoff = min(backoff * 2, 5.0)
                    continue
            try:
                msg = self._m.recv_match(blocking=True, timeout=0.5)
            except Exception as e:  # serial dicabut, socket error
                log.warning("Koneksi error: %s - reconnect", e)
                self._close()
                self.state.link = "lost"
                self._emit_link()
                continue
            self._check_timeout()
            if msg is None:
                continue
            try:
                self._handle(msg)
            except Exception:  # jangan sampai thread pembaca mati karena satu pesan aneh
                log.exception("gagal memproses %s", msg.get_type())

    def _check_timeout(self) -> None:
        if self.state.link == "connected" and (self.state.heartbeat_age() or 0) > 5.0:
            self.state.link = "lost"
            self._emit_link()

    def _gcs_heartbeat(self) -> None:
        while not self._stop.wait(1.0):
            with contextlib.suppress(Exception):
                self.send("heartbeat_send", mavlink.MAV_TYPE_GCS, mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)

    # ------------------------------------------------------------------ kirim / terima
    def send(self, method: str, *args) -> None:
        with self._send_lock:
            if self._m is None:
                raise TransportError("tidak terhubung")
            getattr(self._m.mav, method)(*args)

    @contextlib.contextmanager
    def subscribe(self, types: set[str] | list[str]) -> Iterator[queue.Queue]:
        q: queue.Queue = queue.Queue()
        entry = (set(types), q)
        with self._subs_lock:
            self._subs.append(entry)
        try:
            yield q
        finally:
            with self._subs_lock:
                self._subs.remove(entry)

    def add_raw_listener(self, fn: Callable[[object], None]) -> None:
        self._raw_listeners.append(fn)

    def _emit(self, event: dict) -> None:
        with contextlib.suppress(Exception):
            self._on_event(event)

    def _emit_link(self) -> None:
        self._emit({"type": "link", "link": self.state.link, "device": self.state.device})

    # ------------------------------------------------------------------ handler pesan
    def _handle(self, msg) -> None:
        mtype = msg.get_type()
        if mtype == "BAD_DATA":
            return
        src_sys = msg.get_srcSystem()
        src_comp = msg.get_srcComponent()
        s = self.state

        if mtype == "HEARTBEAT":
            if msg.type == mavlink.MAV_TYPE_GCS or msg.autopilot == mavlink.MAV_AUTOPILOT_INVALID:
                return  # heartbeat GCS lain / komponen non-autopilot
            gap = s.heartbeat_age()
            s.last_heartbeat = time.time()
            s.target_system, s.target_component = src_sys, src_comp
            s.vehicle_type = msg.type
            s.armed = bool(msg.base_mode & mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            s.mode = mavutil.mode_string_v10(msg)
            s.system_status = msg.system_status
            if s.link != "connected":
                s.link = "connected"
                self._emit_link()
            if self._need_streams or (gap is not None and gap > 5.0):
                self._need_streams = False
                threading.Thread(target=self._request_streams, daemon=True).start()
        elif src_sys != s.target_system and s.last_heartbeat:
            return  # abaikan sistem lain di link yang sama
        elif mtype == "ATTITUDE":
            import math
            s.roll, s.pitch, s.yaw = (math.degrees(msg.roll), math.degrees(msg.pitch), math.degrees(msg.yaw))
        elif mtype == "GLOBAL_POSITION_INT":
            if msg.lat or msg.lon:
                s.lat, s.lon = msg.lat / 1e7, msg.lon / 1e7
                s.add_trail_point(s.lat, s.lon)
            s.alt_rel = msg.relative_alt / 1000.0
            s.alt_msl = msg.alt / 1000.0
            if msg.hdg != 65535:
                s.heading = msg.hdg / 100.0
        elif mtype == "VFR_HUD":
            s.groundspeed, s.climb, s.throttle = msg.groundspeed, msg.climb, msg.throttle
        elif mtype == "SYS_STATUS":
            s.battery_v = msg.voltage_battery / 1000.0 if msg.voltage_battery != 65535 else None
            s.battery_a = msg.current_battery / 100.0 if msg.current_battery >= 0 else None
            s.battery_pct = msg.battery_remaining if msg.battery_remaining >= 0 else None
            bit = mavlink.MAV_SYS_STATUS_PREARM_CHECK
            if msg.onboard_control_sensors_present & bit:
                s.prearm_ok = bool(msg.onboard_control_sensors_health & bit)
        elif mtype == "GPS_RAW_INT":
            s.fix_type = msg.fix_type
            s.satellites = msg.satellites_visible
            s.hdop = msg.eph / 100.0 if msg.eph != 65535 else None
        elif mtype == "HOME_POSITION":
            s.home_lat, s.home_lon, s.home_alt = msg.latitude / 1e7, msg.longitude / 1e7, msg.altitude / 1000.0
        elif mtype == "MISSION_CURRENT":
            s.mission_seq = msg.seq
        elif mtype == "SERVO_OUTPUT_RAW":
            for i in range(1, 17):
                v = getattr(msg, f"servo{i}_raw", None)
                if v:
                    s.servo[i] = v
        elif mtype == "STATUSTEXT":
            text = msg.text if isinstance(msg.text, str) else msg.text.decode(errors="replace")
            text = text.rstrip("\x00")
            s.statustext.append(StatusText(time.time(), msg.severity, text))
            m = _FW_RE.search(text)
            if m and not s.firmware:
                s.firmware = f"{m.group(1)} {m.group(2)}"
            self._emit({"type": "statustext", "severity": msg.severity, "text": text, "t": time.time()})
        elif mtype == "AUTOPILOT_VERSION":
            v = msg.flight_sw_version
            s.firmware = f"ArduCopter {(v >> 24) & 0xFF}.{(v >> 16) & 0xFF}.{(v >> 8) & 0xFF}"
        elif mtype == "PARAM_VALUE":
            name = _pname(msg.param_id)
            self.params[name] = float(msg.param_value)
            self.param_types[name] = msg.param_type
            self.param_count = msg.param_count

        with self._subs_lock:
            subs = list(self._subs)
        for types, q in subs:
            if mtype in types:
                q.put(msg)
        for fn in self._raw_listeners:
            with contextlib.suppress(Exception):
                fn(msg)

    def _request_streams(self) -> None:
        """Minta laju pesan tetap via MAV_CMD_SET_MESSAGE_INTERVAL (+ fallback REQUEST_DATA_STREAM)."""
        time.sleep(0.2)
        for name, hz in STREAM_RATES_HZ.items():
            msg_id = getattr(mavlink, f"MAVLINK_MSG_ID_{name}", None)
            if msg_id is None:
                continue
            with contextlib.suppress(Exception):
                self.send("command_long_send", self.target_system, self.target_component,
                          mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0, msg_id, int(1e6 / hz), 0, 0, 0, 0, 0)
            time.sleep(0.02)
        with contextlib.suppress(Exception):
            self.send("command_long_send", self.target_system, self.target_component,
                      mavlink.MAV_CMD_REQUEST_MESSAGE, 0, mavlink.MAVLINK_MSG_ID_AUTOPILOT_VERSION, 0, 0, 0, 0, 0, 0)

    # ------------------------------------------------------------------ perintah
    def command_long(self, command: int, p1=0.0, p2=0.0, p3=0.0, p4=0.0, p5=0.0, p6=0.0, p7=0.0,
                     wait_ack: bool = True, timeout: float = 3.0) -> int | None:
        """Kirim COMMAND_LONG; kembalikan MAV_RESULT (0 = diterima) atau None jika tidak ada ACK."""
        with self.subscribe({"COMMAND_ACK"}) as q:
            self.send("command_long_send", self.target_system, self.target_component, command, 0,
                      p1, p2, p3, p4, p5, p6, p7)
            if not wait_ack:
                return None
            end = time.time() + timeout
            while time.time() < end:
                try:
                    ack = q.get(timeout=max(0.05, end - time.time()))
                except queue.Empty:
                    break
                if ack.command == command:
                    return ack.result
        return None

    def require_ack(self, command: int, *params, what: str = "perintah", timeout: float = 3.0) -> None:
        res = self.command_long(command, *params, timeout=timeout)
        if res is None:
            raise CommandError(f"{what}: tidak ada balasan dari drone")
        if res not in (mavlink.MAV_RESULT_ACCEPTED, mavlink.MAV_RESULT_IN_PROGRESS):
            name = mavlink.enums["MAV_RESULT"][res].name if res in mavlink.enums["MAV_RESULT"] else res
            raise CommandError(f"{what} ditolak drone ({name})")

    def set_mode(self, mode: str) -> None:
        # mode_mapping_acm berbentuk {nomor: nama}; balik menjadi {nama: nomor}.
        mapping = {name: num for num, name in mavutil.mode_mapping_acm.items()}
        mode = mode.upper()
        if mode not in mapping:
            raise CommandError(f"mode tidak dikenal: {mode}")
        self.require_ack(mavlink.MAV_CMD_DO_SET_MODE, mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                         mapping[mode], what=f"ganti mode {mode}")

    def arm(self, force: bool = False) -> None:
        self.require_ack(mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1, 2989 if force else 0, what="arm")

    def disarm(self, force: bool = False) -> None:
        self.require_ack(mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0, 21196 if force else 0, what="disarm")

    def takeoff(self, alt_m: float) -> None:
        self.require_ack(mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, alt_m, what="takeoff")

    def mission_start(self) -> None:
        self.require_ack(mavlink.MAV_CMD_MISSION_START, 0, 0, what="mulai misi")

    def set_servo(self, channel: int, pwm: int) -> None:
        self.require_ack(mavlink.MAV_CMD_DO_SET_SERVO, channel, pwm, what=f"servo {channel}")

    def gripper(self, gripper_id: int, release: bool) -> None:
        # MAV_CMD_DO_GRIPPER param2: 0 = release, 1 = grab
        self.require_ack(mavlink.MAV_CMD_DO_GRIPPER, gripper_id, 0 if release else 1, what="gripper")

    def send_rtcm(self, flags: int, data: bytes) -> None:
        padded = data + bytes(180 - len(data))
        self.send("gps_rtcm_data_send", flags, len(data), padded)

    # ------------------------------------------------------------------ ParamTransport
    def is_armed(self) -> bool:
        return self.state.armed

    def firmware_version(self) -> str | None:
        return self.state.firmware

    def fetch_all_params(self, progress=None, timeout: float = 90.0) -> dict[str, float]:
        if not self.connected:
            raise TransportError("tidak terhubung ke drone")
        received: dict[int, tuple[str, float]] = {}
        total: int | None = None
        start = last_rx = time.time()
        retries = 0
        with self.subscribe({"PARAM_VALUE"}) as q:
            self.send("param_request_list_send", self.target_system, self.target_component)
            while True:
                try:
                    msg = q.get(timeout=0.5)
                except queue.Empty:
                    now = time.time()
                    if now - start > timeout:
                        raise TransportError(f"timeout unduh parameter ({len(received)}/{total})")
                    if now - last_rx > 2.0:
                        if total is None:
                            if retries > 3:
                                raise TransportError("drone tidak mengirim daftar parameter")
                            self.send("param_request_list_send", self.target_system, self.target_component)
                        else:
                            missing = [i for i in range(total) if i not in received][:30]
                            for idx in missing:
                                self.send("param_request_read_send", self.target_system, self.target_component,
                                          b"", idx)
                        retries += 1
                        last_rx = now
                        if retries > 25:
                            raise TransportError(f"parameter tidak lengkap ({len(received)}/{total})")
                    continue
                last_rx = time.time()
                if msg.param_index == 65535 or msg.param_index < 0:
                    continue
                total = msg.param_count
                received[msg.param_index] = (_pname(msg.param_id), float(msg.param_value))
                if progress and (len(received) % 25 == 0 or len(received) == total):
                    progress(len(received), total)
                if total and len(received) >= total:
                    break
        return {n: v for n, v in received.values()}

    def set_param(self, name: str, value: float, timeout: float = 1.5) -> float | None:
        ptype = self.param_types.get(name, mavlink.MAV_PARAM_TYPE_REAL32)
        with self.subscribe({"PARAM_VALUE"}) as q:
            self.send("param_set_send", self.target_system, self.target_component,
                      name.encode("ascii"), float(value), ptype)
            end = time.time() + timeout
            while time.time() < end:
                try:
                    msg = q.get(timeout=max(0.05, end - time.time()))
                except queue.Empty:
                    break
                if _pname(msg.param_id) == name:
                    return float(msg.param_value)
        return None

    def reboot_and_wait(self, timeout: float = 60.0) -> bool:
        if self.state.armed:
            raise TransportError("tidak boleh reboot saat armed")
        t0 = time.time()
        self.command_long(mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, 1, wait_ack=True, timeout=2)
        # tunggu heartbeat hilang (gap) lalu kembali
        gap_seen = False
        while time.time() - t0 < timeout:
            age = self.state.heartbeat_age() or 0
            if not gap_seen and age > 2.5:
                gap_seen = True
            if gap_seen and self.connected and age < 1.5:
                time.sleep(3.0)  # beri waktu parameter & sensor inisialisasi
                return True
            time.sleep(0.2)
        return False


def _fix_windows_udp(m) -> None:
    """Windows: matikan SIO_UDP_CONNRESET. Tanpa ini, satu ICMP 'port unreachable' (mis. ESP32
    sedang reboot) membuat recvfrom melempar ConnectionResetError 10054 dan socket UDP macet."""
    import socket

    from .winudp import disable_udp_connreset
    port = getattr(m, "port", None)
    if isinstance(port, socket.socket):
        disable_udp_connreset(port)


def _pname(pid) -> str:
    if isinstance(pid, bytes):
        pid = pid.decode("ascii", errors="ignore")
    return pid.rstrip("\x00").strip()
