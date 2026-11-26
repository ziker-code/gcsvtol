"""Mini simulator drone MAVLink (UDP) untuk demo UI & uji integrasi TANPA hardware/SITL.

BUKAN pengganti ArduPilot SITL! Ia hanya meniru protokol yang dipakai KRTI GCS:
heartbeat, telemetri dasar, parameter (list/read/set + reboot + parameter notch yang baru muncul
setelah INS_HNTCH_ENABLE=1), arm/disarm, ganti mode, servo, misi (upload/download), GPS_RTCM_DATA.
Untuk uji perilaku terbang yang sesungguhnya tetap gunakan SITL (lihat docs/SITL.md).

Pemakaian:
    python scripts/mini_sim.py                 # kirim ke GCS di udp 127.0.0.1:14550
    python -m krti_gcs --connect udp:0.0.0.0:14550
"""
from __future__ import annotations

import argparse
import math
import os
import random
import threading
import time

os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil  # noqa: E402
from pymavlink.dialects.v20 import ardupilotmega as mavlink  # noqa: E402

MODES = {"STABILIZE": 0, "ALT_HOLD": 2, "AUTO": 3, "GUIDED": 4, "LOITER": 5, "RTL": 6, "LAND": 9}
HOME = (-6.5560, 106.7270, 180.0)

BASE_PARAMS = {
    # kalibrasi (tidak boleh berubah oleh upload preset)
    "COMPASS_OFS_X": 12.0, "COMPASS_OFS_Y": -40.0, "COMPASS_OFS_Z": 5.0, "COMPASS_DEV_ID": 97539.0,
    "INS_ACCOFFS_X": 0.05, "INS_ACCOFFS_Y": -0.02, "INS_ACC_ID": 2753028.0, "RC1_MIN": 988.0, "RC1_MAX": 2012.0,
    "STAT_RUNTIME": 3600.0, "AHRS_TRIM_X": 0.01,
    # parameter umum (default ArduCopter kira-kira)
    "FRAME_CLASS": 0, "FRAME_TYPE": 1, "ANGLE_MAX": 3000, "MOT_THST_EXPO": 0.65, "MOT_SPIN_ARM": 0.1,
    "MOT_SPIN_MIN": 0.15, "INS_GYRO_FILTER": 20, "INS_HNTCH_ENABLE": 0, "ATC_RAT_RLL_P": 0.135,
    "ATC_RAT_RLL_I": 0.135, "ATC_RAT_RLL_D": 0.0036, "ATC_RAT_PIT_P": 0.135, "ATC_RAT_PIT_I": 0.135,
    "ATC_RAT_PIT_D": 0.0036, "FS_THR_ENABLE": 1, "FS_THR_VALUE": 975, "FS_GCS_ENABLE": 0, "FS_EKF_ACTION": 1,
    "BATT_FS_LOW_ACT": 0, "BATT_FS_CRT_ACT": 0, "BATT_MONITOR": 4, "BATT_CAPACITY": 3300, "BATT_LOW_VOLT": 10.5,
    "BATT_CRT_VOLT": 0, "FLTMODE1": 0, "FLTMODE2": 2, "FLTMODE3": 5, "FLTMODE4": 3, "FLTMODE5": 6,
    "FLTMODE6": 9, "FENCE_ENABLE": 0, "FENCE_TYPE": 7, "FENCE_ALT_MAX": 100, "FENCE_RADIUS": 300,
    "FENCE_ACTION": 1, "LOG_DISARMED": 0, "ARMING_CHECK": 1, "WPNAV_SPEED": 1000, "RTL_ALT": 1500,
    "LAND_SPEED": 50, "CAN_P1_DRIVER": 0, "CAN_D1_PROTOCOL": 1, "GPS1_TYPE": 1, "GPS_INJECT_TO": 127,
    "SERIAL1_PROTOCOL": 2, "RSSI_TYPE": 0, "SERVO1_FUNCTION": 33, "SERVO2_FUNCTION": 34, "SERVO3_FUNCTION": 35,
    "SERVO4_FUNCTION": 36, "SERVO9_FUNCTION": 0, "SERVO9_MIN": 1100, "SERVO9_MAX": 1900, "SYSID_THISMAV": 1,
}
NOTCH_PARAMS = {"INS_HNTCH_MODE": 1, "INS_HNTCH_FREQ": 80, "INS_HNTCH_BW": 40, "INS_HNTCH_REF": 0}


class MiniSim:
    def __init__(self, target: str, sysid: int = 1):
        self.m = mavutil.mavlink_connection(target, source_system=sysid, source_component=1)
        if target.startswith("udpout:"):
            # Di Windows pymavlink mengikat udpout ke port yang SAMA dengan tujuan → bentrok dengan GCS
            # di laptop yang sama. Ganti dengan socket di port acak.
            import socket
            self.m.port.close()
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("0.0.0.0", 0))
            s.setblocking(False)
            try:  # Windows: abaikan ICMP port unreachable saat GCS sedang mati
                from krti_gcs.connection.winudp import disable_udp_connreset
                disable_udp_connreset(s)
            except ImportError:
                pass
            self.m.port = s
            self.m.fd = s.fileno()
        self.params: dict[str, float] = dict(BASE_PARAMS)
        self.armed = False
        self.mode = "STABILIZE"
        self.alt = 0.0
        self.t0 = time.time()
        self.lat, self.lon = HOME[0], HOME[1]
        self.servo = {i: 0 for i in range(1, 17)}
        self.servo[9] = 1500
        self.mission: list = []
        self._incoming: dict[int, object] = {}
        self._incoming_count = 0
        self.rebooting_until = 0.0
        self.rtcm_bytes = 0
        self.statustexts = ["ArduCopter V4.6.3 (minisim)", "Frame: QUAD/X"]
        self.lock = threading.Lock()

    # ------------------------------------------------------------- helpers
    def names(self) -> list[str]:
        return sorted(self.params)

    def send_param(self, name: str) -> None:
        names = self.names()
        self.m.mav.param_value_send(name.encode(), float(self.params[name]), mavlink.MAV_PARAM_TYPE_REAL32,
                                    len(names), names.index(name))

    def text(self, severity: int, s: str) -> None:
        self.m.mav.statustext_send(severity, s.encode()[:50])

    # ------------------------------------------------------------- loops
    def telemetry_loop(self) -> None:
        k = 0
        while True:
            time.sleep(0.1)
            k += 1
            if time.time() < self.rebooting_until:
                continue
            t = time.time() - self.t0
            if self.armed and self.mode in ("AUTO", "GUIDED", "LOITER"):
                self.alt = min(10.0, self.alt + 0.2)
                r = 25.0
                self.lat = HOME[0] + (r * math.sin(t / 10)) / 111_320
                self.lon = HOME[1] + (r * math.cos(t / 10) - r) / 110_500
            elif self.mode in ("LAND", "RTL"):
                self.alt = max(0.0, self.alt - 0.15)
                self.lat += (HOME[0] - self.lat) * 0.05
                self.lon += (HOME[1] - self.lon) * 0.05
                if self.alt == 0 and self.armed:
                    self.armed = False
                    self.text(6, "Disarming motors")
            with self.lock:
                if k % 10 == 0:
                    base = mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED | (
                        mavlink.MAV_MODE_FLAG_SAFETY_ARMED if self.armed else 0)
                    self.m.mav.heartbeat_send(mavlink.MAV_TYPE_QUADROTOR, mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA,
                                              base, MODES[self.mode], 4 if self.armed else 3)
                    volt = int((16.6 - t / 600) * 1000)
                    prearm = mavlink.MAV_SYS_STATUS_PREARM_CHECK
                    self.m.mav.sys_status_send(prearm, prearm, prearm, 300, volt, 1200 if self.armed else 50,
                                               80, 0, 0, 0, 0, 0, 0)
                    fix = 6 if self.rtcm_bytes else 3
                    self.m.mav.gps_raw_int_send(int(t * 1e6), fix, int(self.lat * 1e7), int(self.lon * 1e7),
                                                int((HOME[2] + self.alt) * 1000), 60, 80, 0, 0, 18)
                    self.m.mav.home_position_send(int(HOME[0] * 1e7), int(HOME[1] * 1e7), int(HOME[2] * 1000),
                                                  0, 0, 0, [1, 0, 0, 0], 0, 0, 0)
                    sv = [self.servo[i] for i in range(1, 17)]
                    self.m.mav.servo_output_raw_send(int(t * 1e6), 0, *sv)
                    if self.statustexts:
                        self.text(6, self.statustexts.pop(0))
                self.m.mav.attitude_send(int(t * 1000), 0.05 * math.sin(t), 0.04 * math.cos(t), (t / 10) % 6.28,
                                         0, 0, 0)
                self.m.mav.global_position_int_send(int(t * 1000), int(self.lat * 1e7), int(self.lon * 1e7),
                                                    int((HOME[2] + self.alt) * 1000), int(self.alt * 1000),
                                                    0, 0, 0, int((t * 5.7) % 360 * 100))
                self.m.mav.vfr_hud_send(0, 2.5 if self.armed else 0, int((t * 5.7) % 360), 45 if self.armed else 0,
                                        HOME[2] + self.alt, 0)

    def rx_loop(self) -> None:
        while True:
            try:
                msg = self.m.recv_match(blocking=True, timeout=1)
            except OSError:  # Windows: ECONNRESET UDP saat GCS ditutup - buang & lanjut
                continue
            if msg is None or time.time() < self.rebooting_until:
                continue
            with self.lock:
                self.handle(msg)

    # ------------------------------------------------------------- handler
    def handle(self, msg) -> None:
        t = msg.get_type()
        if t == "PARAM_REQUEST_LIST":
            threading.Thread(target=self._send_all_params, daemon=True).start()
        elif t == "PARAM_REQUEST_READ":
            names = self.names()
            if 0 <= msg.param_index < len(names):
                self.send_param(names[msg.param_index])
            else:
                pid = msg.param_id if isinstance(msg.param_id, str) else msg.param_id.decode()
                if pid.rstrip("\x00") in self.params:
                    self.send_param(pid.rstrip("\x00"))
        elif t == "PARAM_SET":
            pid = msg.param_id if isinstance(msg.param_id, str) else msg.param_id.decode()
            name = pid.rstrip("\x00")
            if name in self.params:
                if not (self.armed and name.startswith("FRAME_")):
                    self.params[name] = msg.param_value
                self.send_param(name)
        elif t == "COMMAND_LONG":
            self.command(msg)
        elif t == "MISSION_COUNT":
            self._incoming_count, self._incoming = msg.count, {}
            self.m.mav.mission_request_int_send(msg.get_srcSystem(), msg.get_srcComponent(), 0, 0)
        elif t == "MISSION_ITEM_INT":
            self._incoming[msg.seq] = msg
            if msg.seq + 1 < self._incoming_count:
                self.m.mav.mission_request_int_send(msg.get_srcSystem(), msg.get_srcComponent(), msg.seq + 1, 0)
            else:
                self.mission = [self._incoming[i] for i in range(self._incoming_count)]
                self.m.mav.mission_ack_send(msg.get_srcSystem(), msg.get_srcComponent(),
                                            mavlink.MAV_MISSION_ACCEPTED, 0)
        elif t == "MISSION_REQUEST_LIST":
            self.m.mav.mission_count_send(msg.get_srcSystem(), msg.get_srcComponent(), len(self.mission), 0)
        elif t == "MISSION_REQUEST_INT":
            if msg.seq < len(self.mission):
                it = self.mission[msg.seq]
                self.m.mav.mission_item_int_send(msg.get_srcSystem(), msg.get_srcComponent(), it.seq, it.frame,
                                                 it.command, 0, it.autocontinue, it.param1, it.param2, it.param3,
                                                 it.param4, it.x, it.y, it.z, 0)
        elif t == "GPS_RTCM_DATA":
            self.rtcm_bytes += msg.len

    def _send_all_params(self) -> None:
        for n in self.names():
            with self.lock:
                if random.random() < 0.01:  # simulasikan paket hilang → GCS harus minta ulang
                    continue
                self.send_param(n)
            time.sleep(0.002)

    def ack(self, msg, result=mavlink.MAV_RESULT_ACCEPTED) -> None:
        self.m.mav.command_ack_send(msg.command, result)

    def command(self, msg) -> None:
        c = msg.command
        if c == mavlink.MAV_CMD_COMPONENT_ARM_DISARM:
            self.armed = msg.param1 == 1
            if not self.armed:
                self.alt = 0.0
            self.text(6, "Arming motors" if self.armed else "Disarming motors")
            self.ack(msg)
        elif c == mavlink.MAV_CMD_DO_SET_MODE:
            name = next((k for k, v in MODES.items() if v == int(msg.param2)), None)
            if name:
                self.mode = name
                self.ack(msg)
            else:
                self.ack(msg, mavlink.MAV_RESULT_DENIED)
        elif c == mavlink.MAV_CMD_DO_SET_SERVO:
            self.servo[int(msg.param1)] = int(msg.param2)
            self.ack(msg)
        elif c in (mavlink.MAV_CMD_NAV_TAKEOFF, mavlink.MAV_CMD_MISSION_START, mavlink.MAV_CMD_DO_GRIPPER):
            self.ack(msg)
        elif c == mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN:
            if self.armed:
                self.ack(msg, mavlink.MAV_RESULT_DENIED)
                return
            self.ack(msg)
            self.rebooting_until = time.time() + 4
            if self.params.get("INS_HNTCH_ENABLE"):
                for k, v in NOTCH_PARAMS.items():
                    self.params.setdefault(k, v)
            self.statustexts += ["ArduCopter V4.6.3 (minisim)", "Frame: QUAD/X"]
        else:
            self.ack(msg)  # SET_MESSAGE_INTERVAL, REQUEST_MESSAGE, dll.
            if c == mavlink.MAV_CMD_REQUEST_MESSAGE and int(msg.param1) == mavlink.MAVLINK_MSG_ID_AUTOPILOT_VERSION:
                ver = (4 << 24) | (6 << 16) | (3 << 8) | 255
                self.m.mav.autopilot_version_send(0, ver, 0, 0, 0, [0] * 8, [0] * 8, [0] * 8, 0, 0, 0)

    def run(self) -> None:
        threading.Thread(target=self.telemetry_loop, daemon=True).start()
        self.rx_loop()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", default="udpout:127.0.0.1:14550", help="alamat GCS (default udpout:127.0.0.1:14550)")
    args = ap.parse_args()
    print(f"Mini sim mengirim ke {args.target}. Hubungkan GCS ke udp:0.0.0.0:14550. Ctrl+C untuk berhenti.")
    MiniSim(args.target).run()


if __name__ == "__main__":
    main()
