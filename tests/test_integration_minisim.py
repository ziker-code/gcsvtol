"""Uji integrasi ConnectionManager (MAVLink sungguhan via UDP) melawan scripts/mini_sim.py.

Menguji jalur yang tidak tercakup drone palsu: heartbeat, unduh parameter (dengan paket hilang),
PARAM_SET + read-back, reboot, COMMAND_ACK, protokol misi, dan GPS_RTCM_DATA.
"""
from __future__ import annotations

import importlib.util
import socket
import threading
import time
from pathlib import Path

import pytest

from krti_gcs.connection.manager import ConnectionManager
from krti_gcs.mission import protocol
from krti_gcs.mission.builder import build_items
from krti_gcs.mission.models import RawItem
from krti_gcs.presets.history import History
from krti_gcs.presets.uploader import Uploader
from krti_gcs.rtk.relay import RtkRelay
from krti_gcs.rtk.rtcm import build_rtcm_frame

from .test_mission import DROP, HOME, template

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def link():
    spec = importlib.util.spec_from_file_location("mini_sim", ROOT / "scripts" / "mini_sim.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    port = _free_port()
    conn = ConnectionManager()
    conn.connect(f"udpin:127.0.0.1:{port}")
    time.sleep(0.3)
    sim = mod.MiniSim(f"udpout:127.0.0.1:{port}")
    threading.Thread(target=sim.run, daemon=True).start()
    assert conn.wait_connected(10), "tidak ada heartbeat dari mini sim"
    yield conn, sim
    conn.disconnect()


def test_heartbeat_and_telemetry(link):
    conn, _ = link
    time.sleep(1.5)
    s = conn.state
    assert s.link == "connected" and s.heartbeat_color() == "green"
    assert s.lat is not None and s.battery_v and s.battery_v > 15
    assert s.firmware == "ArduCopter 4.6.3"


def test_upload_preset_over_mavlink(link, service, store, tmp_path):
    conn, sim = link
    merged = service.assemble("VTOL-01").merged
    calib_before = {k: sim.params[k] for k in ("COMPASS_OFS_X", "INS_ACCOFFS_X", "RC1_MIN")}
    rep = Uploader(conn, store.denylist, History(tmp_path)).run(merged)
    assert rep.result == "hijau", [(p.name, p.result, p.note) for p in rep.params if p.result not in ("ok", "same")]
    assert rep.rebooted
    assert sim.params["FRAME_CLASS"] == 1 and sim.params["INS_HNTCH_FREQ"] == 120
    assert {k: sim.params[k] for k in calib_before} == calib_before


def test_commands_and_servo(link):
    conn, sim = link
    conn.set_servo(9, 1900)
    assert sim.servo[9] == 1900
    conn.set_mode("LOITER")
    time.sleep(1.2)
    assert conn.state.mode == "LOITER"
    conn.set_mode("STABILIZE")


def test_mission_roundtrip(link):
    conn, _ = link
    items = build_items(template(), DROP)
    home = RawItem(command=16, frame=0, x=int(HOME[0] * 1e7), y=int(HOME[1] * 1e7))
    protocol.upload(conn, items, home)
    assert protocol.compare(items, protocol.download(conn)) == []


def test_rtcm_relay_reaches_drone(link, tmp_path):
    conn, sim = link
    before = sim.rtcm_bytes
    relay = RtkRelay(conn, tmp_path / "b.json")
    frame = build_rtcm_frame(1077, bytes(400))
    relay.process(frame * 3)
    time.sleep(0.5)
    assert sim.rtcm_bytes - before == 3 * len(frame)


def test_gcs_restart_recovers_udp_link(link):
    """Regresi: setelah GCS ditutup & dibuka lagi (drone/ESP32 tetap mengirim), link UDP harus pulih
    (Windows: ICMP port unreachable tidak boleh membuat socket macet)."""
    conn, sim = link
    device = conn._device  # noqa: SLF001
    conn.disconnect()
    time.sleep(2)
    conn.connect(device)
    assert conn.wait_connected(10)
    conn.state.firmware = None
    deadline = time.time() + 6
    while time.time() < deadline and conn.state.firmware is None:
        time.sleep(0.2)
    assert conn.state.firmware == "ArduCopter 4.6.3"  # artinya perintah GCS sampai ke drone lagi
