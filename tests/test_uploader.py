"""Unit test alur upload satu klik (PRD 5.5, kriteria P-04, P-05, P-06) dengan drone palsu."""
from __future__ import annotations

import pytest

from krti_gcs.presets.history import History
from krti_gcs.presets.uploader import UploadBlocked, Uploader, merged_from_params

from .conftest import drone_params_for
from .fakes import FakeDrone

CALIB = {"COMPASS_OFS_X": 12.0, "COMPASS_OFS_Y": -40.0, "INS_ACCOFFS_X": 0.05, "RC1_MIN": 1000.0}


def make_drone(service):
    d = FakeDrone(drone_params_for(service))
    d.hidden["INS_HNTCH_ENABLE"] = {"INS_HNTCH_MODE": 0.0, "INS_HNTCH_FREQ": 80.0, "INS_HNTCH_BW": 40.0}
    return d


def run(service, store, drone, tmp_path, **kw):
    merged = service.assemble("VTOL-01").merged
    events = []
    up = Uploader(drone, store.denylist, History(tmp_path / "history"), events.append)
    return up.run(merged, **kw), events


@pytest.mark.parametrize("attempt", range(5))  # P-05: hijau 5 kali berturut-turut
def test_full_upload_green_with_reboot_and_new_params(service, store, tmp_path, attempt):
    drone = make_drone(service)
    rep, events = run(service, store, drone, tmp_path)
    assert rep.result == "hijau", [(p.name, p.result, p.note) for p in rep.params if p.result not in ("ok", "same")]
    assert rep.rebooted and drone.reboots >= 1                      # P-06 reboot terpandu
    assert drone.params["INS_HNTCH_FREQ"] == 120                    # parameter yang muncul setelah reboot ikut terpasang
    for k, v in CALIB.items():                                      # P-04 kalibrasi tidak berubah
        assert drone.params[k] == v
    assert not any(n in drone.set_calls for n in CALIB)
    assert {e["phase"] for e in events} >= {"snapshot", "upload", "reboot", "verify", "done"}
    files = {p.name for p in (tmp_path / "history" / "VTOL-01").iterdir()}
    assert rep.snapshot_before in files and rep.snapshot_after in files and rep.report_file in files


def test_second_upload_has_nothing_to_send(service, store, tmp_path):
    drone = make_drone(service)
    run(service, store, drone, tmp_path)
    drone.set_calls.clear()
    rep, _ = run(service, store, drone, tmp_path)
    assert rep.result == "hijau" and drone.set_calls == [] and drone.reboots == 1


def test_upload_blocked_when_armed(service, store, tmp_path):
    drone = make_drone(service)
    drone.armed = True
    with pytest.raises(UploadBlocked):
        run(service, store, drone, tmp_path)
    assert drone.set_calls == []


def test_failed_param_is_red_and_retried_3x(service, store, tmp_path):
    drone = make_drone(service)
    drone.reject.add("ANGLE_MAX")
    rep, _ = run(service, store, drone, tmp_path)
    assert rep.result == "merah"
    res = next(p for p in rep.params if p.name == "ANGLE_MAX")
    assert res.result == "failed" and res.attempts == 3


def test_deselected_rows_are_yellow(service, store, tmp_path):
    drone = make_drone(service)
    merged = service.assemble("VTOL-01").merged
    selected = set(merged.params) - {"ANGLE_MAX"}
    rep, _ = run(service, store, drone, tmp_path, selected=selected)
    assert rep.result == "kuning"
    assert next(p for p in rep.params if p.name == "ANGLE_MAX").result == "skipped_user"
    assert "ANGLE_MAX" not in drone.set_calls


def test_unknown_on_drone_is_red_and_skipped(service, store, tmp_path):
    drone = make_drone(service)
    drone.hidden.clear()  # notch tidak pernah muncul (mis. firmware tanpa fitur)
    rep, _ = run(service, store, drone, tmp_path)
    assert rep.result == "merah"
    r = next(p for p in rep.params if p.name == "INS_HNTCH_FREQ")
    assert r.result == "unknown" and "INS_HNTCH_FREQ" not in drone.set_calls


def test_reboot_not_allowed_leaves_pending(service, store, tmp_path):
    drone = make_drone(service)
    rep, _ = run(service, store, drone, tmp_path, allow_reboot=False)
    assert drone.reboots == 0 and rep.reboot_pending
    assert rep.result in ("kuning", "merah")


def test_rollback_from_snapshot(service, store, tmp_path):
    drone = make_drone(service)
    before = dict(drone.params)
    run(service, store, drone, tmp_path)
    assert drone.params["FRAME_CLASS"] == 1
    snap = {n: v for n, v in before.items() if not store.denylist.is_denied(n)}
    up = Uploader(drone, store.denylist, None)
    rep = up.run(merged_from_params(snap, "VTOL-01", "snapshot:sebelum"))
    assert drone.params["FRAME_CLASS"] == 0 and rep.result == "hijau"
