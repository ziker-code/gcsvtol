"""Unit test Preset Engine: loader, merge, denylist, validator, diff, writer, history, CLI."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from krti_gcs.presets import cli
from krti_gcs.presets.denylist import Denylist
from krti_gcs.presets.diff import compute_diff, values_equal
from krti_gcs.presets.history import History, format_param_file, parse_param_file
from krti_gcs.presets.merge import merge_layers
from krti_gcs.presets.models import ParamStatus, PresetLayer, Profile
from krti_gcs.presets.validator import validate_layer
from krti_gcs.presets.writer import SaveItem, SaveRejected, save_to_layer

from .conftest import drone_params_for


def L(name, params, kind="base", gcs=None, fw="ArduCopter 4.6.3"):
    return PresetLayer.model_validate({"layer": name, "kind": kind, "firmware": fw, "params": params,
                                       **({"gcs": gcs} if gcs else {})})


def P(value, status="awal", alasan="tes", log=None):
    d = {"value": value, "status": status, "alasan": alasan}
    if log:
        d["log"] = log
    return d


# ------------------------------------------------------------------ repo presets
def test_repo_presets_valid(store, service):
    assert store.errors == []
    assert "VTOL-01" in store.profiles
    res = service.assemble("VTOL-01")
    assert res.ok, [i.message for i in res.issues]
    # 100% parameter punya alasan + status (metrik PRD)
    for ll in store.layers.values():
        for p in ll.layer.params.values():
            assert p.alasan and p.status


def test_cli_validate_ok(presets_dir, capsys):
    assert cli.main(["--presets", str(presets_dir), "validate"]) == 0
    assert "0 error" in capsys.readouterr().out


# ------------------------------------------------------------------ merge (5.3)
def test_merge_upper_layer_wins_and_records_origin(meta):
    a = L("base", {"WPNAV_SPEED": P(500), "RTL_ALT": P(1500)})
    b = L("misi", {"WPNAV_SPEED": P(300)}, kind="mission")
    prof = Profile(profile="X", layers=["base", "misi"])
    m = merge_layers(prof, [a, b], meta)
    assert m.params["WPNAV_SPEED"].value == 300
    assert m.params["WPNAV_SPEED"].layer == "misi"
    assert m.params["WPNAV_SPEED"].overridden == ["base"]
    assert m.params["RTL_ALT"].layer == "base"


def test_merge_reboot_from_metadata_and_override(meta):
    a = L("hw", {"FRAME_CLASS": P(1), "ANGLE_MAX": P(3000), "RSSI_TYPE": {**P(3), "reboot": True}})
    m = merge_layers(Profile(profile="X", layers=["hw"]), [a], meta)
    assert m.params["FRAME_CLASS"].reboot is True      # dari metadata
    assert m.params["ANGLE_MAX"].reboot is False
    assert m.params["RSSI_TYPE"].reboot is True        # override preset


def test_merge_gcs_settings():
    a = L("base", {}, gcs={"require_rtk": True, "mission": {"max_alt_m": 40, "default_alt_m": 10}})
    b = L("misi", {}, kind="mission", gcs={"mission": {"default_alt_m": 8}, "drop": {"pwm_open": 2000}})
    m = merge_layers(Profile(profile="X", layers=["base", "misi"]), [a, b])
    assert m.gcs.require_rtk is True
    assert m.gcs.mission.max_alt_m == 40 and m.gcs.mission.default_alt_m == 8
    assert m.gcs.drop.pwm_open == 2000


def test_untouched_params_not_in_merge(service):
    m = service.assemble("VTOL-01").merged
    assert "COMPASS_OFS_X" not in m.params


# ------------------------------------------------------------------ denylist (5.4)
@pytest.mark.parametrize("name", ["COMPASS_OFS_X", "COMPASS_DEV_ID2", "INS_ACC2_ID", "INS_GYR_ID",
                                  "INS_ACCOFFS_Y", "AHRS_TRIM_X", "RC3_MIN", "RC12_TRIM", "BARO1_GND_PRESS",
                                  "STAT_RUNTIME", "COMPASS_PRIO1_ID", "INS_GYROFFS_Z"])
def test_denylist_matches(name):
    assert Denylist().is_denied(name)


@pytest.mark.parametrize("name", ["SERVO9_MIN", "RC_OPTIONS", "ATC_RAT_RLL_P", "COMPASS_USE", "INS_GYRO_FILTER"])
def test_denylist_allows(name):
    assert not Denylist().is_denied(name)


def test_repo_denylist_file_same_as_prd(store):
    for pat in ["COMPASS_OFS*", "INS_ACC*_ID", "RC*_MIN", "STAT_*", "BARO*_GND_PRESS"]:
        assert pat in store.denylist.patterns


# ------------------------------------------------------------------ validator (P-04, P-07, 5.6)
def codes(issues):
    return {i.code for i in issues}


def test_validator_rejects_denylisted(meta):
    assert "E_DENYLIST" in codes(validate_layer(L("x", {"COMPASS_OFS_X": P(10)}), Denylist(), meta))


def test_validator_range(meta):
    issues = validate_layer(L("x", {"ANGLE_MAX": P(9000)}), Denylist(), meta)
    assert "E_RANGE" in codes(issues)
    assert not validate_layer(L("x", {"ANGLE_MAX": P(3000)}), Denylist(), meta)


def test_validator_log_required_for_dites(meta):
    assert "E_LOG" in codes(validate_layer(L("x", {"ANGLE_MAX": P(3000, "dites")}), Denylist(), meta))
    assert not validate_layer(L("x", {"ANGLE_MAX": P(3000, "dites", log="LR-2027-01-12")}), Denylist(), meta)


def test_validator_unknown_readonly_calibration_values(meta):
    c = codes(validate_layer(L("x", {"NOT_A_PARAM": P(1), "INS_ACC_ID": P(1), "FRAME_CLASS": P(99)}),
                             Denylist([]), meta))
    assert {"W_UNKNOWN", "E_READONLY", "W_VALUES"} <= c
    c2 = codes(validate_layer(L("x", {"COMPASS_OFS_X": P(1)}), Denylist([]), meta))
    assert "E_CALIBRATION" in c2


def test_validator_firmware_mismatch(meta):
    issues = validate_layer(L("x", {}, fw="ArduCopter 4.5.7"), Denylist(), meta, "ArduCopter 4.6.3")
    assert "W_FIRMWARE" in codes(issues)


def test_schema_requires_alasan():
    with pytest.raises(Exception):
        L("x", {"ANGLE_MAX": {"value": 3000, "status": "awal", "alasan": "  "}})
    with pytest.raises(Exception):
        L("x", {"ANGLE_MAX": {"value": 3000, "status": "entah", "alasan": "a"}})


def test_broken_yaml_reported(presets_dir):
    (presets_dir / "base" / "rusak.yaml").write_text("layer: [tidak valid", encoding="utf-8")
    from krti_gcs.presets.store import PresetStore
    s = PresetStore.load(presets_dir)
    assert any("rusak.yaml" in e for e in s.errors)


# ------------------------------------------------------------------ diff (P-03)
def test_float32_equality():
    assert values_equal(0.08, 0.07999999821186066)
    assert not values_equal(0.08, 0.09)


def test_diff_actions(service, store):
    merged = service.assemble("VTOL-01").merged
    drone = drone_params_for(service)
    drone["ANGLE_MAX"] = 3000.0  # sudah sama
    rows = {r.name: r for r in compute_diff(merged, drone, store.denylist)}
    assert "ANGLE_MAX" not in rows
    assert rows["FRAME_CLASS"].action == "change" and rows["FRAME_CLASS"].old == 0
    assert rows["INS_HNTCH_FREQ"].action == "unknown"
    assert rows["WPNAV_SPEED"].layer == "misi-drop"
    assert rows["FRAME_CLASS"].category == "Frame & Motor"


def test_diff_fast_enough(service):
    drone = drone_params_for(service)
    drone.update({f"DUMMY_{i}": float(i) for i in range(1200)})
    t0 = time.perf_counter()
    service.diff("VTOL-01", drone, "ArduCopter 4.6.3")
    assert time.perf_counter() - t0 < 2.0  # PRD 8: diff & validasi < 2 detik


# ------------------------------------------------------------------ writer (P-09)
def test_save_to_layer_preserves_comments(presets_dir, store):
    path = presets_dir / "units" / "unit-vtol-01.yaml"
    save_to_layer(path, [SaveItem("ATC_RAT_RLL_P", 0.095, ParamStatus.dites, "hasil tuning lapangan",
                                  "LR-2027-02-01")], store.denylist)
    text = path.read_text(encoding="utf-8")
    assert "# Lapisan 5 (atas)" in text
    assert "ATC_RAT_RLL_P" in text and "LR-2027-02-01" in text
    store.reload()
    p = store.layers["unit-vtol-01"].layer.params["ATC_RAT_RLL_P"]
    assert p.value == pytest.approx(0.095) and p.status == ParamStatus.dites


def test_save_rules(presets_dir, store):
    path = presets_dir / "units" / "unit-vtol-01.yaml"
    with pytest.raises(SaveRejected):
        save_to_layer(path, [SaveItem("ANGLE_MAX", 3000, ParamStatus.final, "a", "LR-1")], store.denylist)
    with pytest.raises(SaveRejected):
        save_to_layer(path, [SaveItem("ANGLE_MAX", 3000, ParamStatus.dites, "a")], store.denylist)
    with pytest.raises(SaveRejected):
        save_to_layer(path, [SaveItem("COMPASS_OFS_X", 1, ParamStatus.awal, "a")], store.denylist)


# ------------------------------------------------------------------ history (P-08)
def test_param_file_roundtrip(tmp_path: Path):
    params = {"A": 1.0, "B": 0.25, "C": -3.0}
    text = format_param_file(params, "header")
    assert parse_param_file(text) == params
    assert parse_param_file("X 1\n# komentar\nY,2.5\n") == {"X": 1.0, "Y": 2.5}
    h = History(tmp_path)
    f = h.save_snapshot("VTOL-01", "20270101-000000", "sebelum", params)
    assert h.load_snapshot("VTOL-01", f.name) == params
    with pytest.raises((FileNotFoundError, ValueError)):
        h.read_file("VTOL-01", "../../etc/passwd")
