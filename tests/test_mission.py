"""Unit test misi: template KRTI, validasi, builder drop, protokol upload/download (M-01..M-06)."""
from __future__ import annotations

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from krti_gcs.mission import protocol
from krti_gcs.mission.builder import build_items, krti_template, validate_mission
from krti_gcs.mission.files import load_mission, save_mission, to_waypoints_file
from krti_gcs.mission.models import Mission, MissionItem, RawItem
from krti_gcs.presets.models import DropConfig, MissionLimits

from .fakes import FakeDrone

HOME = (-6.5560, 106.7270)  # sekitar IPB Dramaga (contoh)


def off(dlat_m: float, dlon_m: float) -> tuple[float, float]:
    return (HOME[0] + dlat_m / 111_320, HOME[1] + dlon_m / 110_500)


DROP = DropConfig(servo_channel=9, pwm_open=1900, pwm_close=1100, hover_before_s=2, hold_open_s=3)
LIM = MissionLimits(min_alt_m=3, max_alt_m=40, max_leg_m=200, fence_radius_m=150)


def template() -> Mission:
    return krti_template([off(30, 0), off(30, 30)], off(60, 30), [off(10, 10)], alt=10, speed=3)


def test_template_shape():
    m = template()
    kinds = [i.kind for i in m.items]
    assert kinds == ["takeoff", "waypoint", "waypoint", "drop", "waypoint", "rtl"]
    assert not [i for i in validate_mission(m, LIM, HOME, DROP) if i.level == "error"]


def test_validation_catches_problems():
    m = template()
    m.items[1].alt = 80                                 # di atas batas
    m.items[2].lat, m.items[2].lon = off(400, 0)        # di luar geofence & leg terlalu jauh
    msgs = " | ".join(i.message for i in validate_mission(m, LIM, HOME, DROP))
    assert "ketinggian" in msgs and "geofence" in msgs and "jarak" in msgs
    assert any(i.level == "error" for i in validate_mission(template(), LIM, HOME, None))  # drop tanpa config


def test_drop_builds_open_then_close_after_hover():
    items = build_items(template(), DROP)
    cmds = [r.command for r in items]
    i_open = next(i for i, r in enumerate(items) if r.command == mavlink.MAV_CMD_DO_SET_SERVO and r.param2 == 1900)
    i_close = next(i for i, r in enumerate(items) if r.command == mavlink.MAV_CMD_DO_SET_SERVO and r.param2 == 1100)
    assert i_open < i_close
    # dua NAV_WAYPOINT di target sebelum servo buka: hover dulu, lalu tahan
    navs_before = [r for r in items[:i_open] if r.command == mavlink.MAV_CMD_NAV_WAYPOINT]
    assert navs_before[-1].x == navs_before[-2].x and navs_before[-2].param1 == 2 and navs_before[-1].param1 == 3
    assert items[i_close - 1].command == mavlink.MAV_CMD_NAV_WAYPOINT
    assert cmds[0] == mavlink.MAV_CMD_NAV_TAKEOFF and cmds[-1] == mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH


def test_gripper_variant():
    items = build_items(template(), DropConfig(method="gripper"))
    grips = [r for r in items if r.command == mavlink.MAV_CMD_DO_GRIPPER]
    assert [g.param2 for g in grips] == [0, 1]


@pytest.mark.parametrize("attempt", range(10))  # M-02: 10 kali tanpa gagal
def test_upload_download_identical(attempt):
    drone = FakeDrone()
    items = build_items(template(), DROP)
    home = RawItem(command=16, frame=0, x=int(HOME[0] * 1e7), y=int(HOME[1] * 1e7))
    progress = []
    protocol.upload(drone, items, home, progress=lambda i, n: progress.append((i, n)))
    assert progress[-1] == (len(items) + 1, len(items) + 1)
    back = protocol.download(drone)
    assert protocol.compare(items, back) == []


def test_compare_detects_difference():
    items = build_items(template(), DROP)
    other = [r.model_copy() for r in items]
    other[2] = other[2].model_copy(update={"z": 99})
    assert protocol.compare(items, other)
    assert protocol.compare(items, other[:-1])


def test_files_roundtrip(tmp_path):
    m = template()
    m.name = "latihan 1"
    save_mission(tmp_path, m)
    assert load_mission(tmp_path, "latihan_1") == m
    wp = to_waypoints_file(build_items(m, DROP), RawItem(command=16, frame=0))
    assert wp.startswith("QGC WPL 110") and len(wp.strip().splitlines()) == len(build_items(m, DROP)) + 2


def test_mission_item_bounds():
    with pytest.raises(Exception):
        MissionItem(kind="waypoint", lat=100, lon=0)
