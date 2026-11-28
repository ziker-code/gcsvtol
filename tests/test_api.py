"""Tes API end-to-end dengan koneksi palsu (FastAPI TestClient)."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from krti_gcs.api.app import create_app
from krti_gcs.config import Settings

from .conftest import drone_params_for
from .fakes import FakeConn
from .test_mission import off, template


@pytest.fixture
def client(tmp_path, presets_dir, service):
    conn = FakeConn(drone_params_for(service))
    conn.hidden["INS_HNTCH_ENABLE"] = {"INS_HNTCH_MODE": 0.0, "INS_HNTCH_FREQ": 80.0, "INS_HNTCH_BW": 40.0}
    settings = Settings(root=tmp_path, presets_dir=presets_dir, frontend_dist=tmp_path / "nope")
    app = create_app(settings, conn)
    with TestClient(app) as c:
        c.conn = conn
        yield c


def tok(client, action):
    r = client.post("/api/action/token", json={"action": action})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def wait_job(client, job):
    for _ in range(100):
        r = client.get(f"/api/presets/upload/{job}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.05)
    raise AssertionError("job tidak selesai")


def test_health_and_presets(client):
    assert client.get("/api/health").json()["ok"]
    p = client.get("/api/presets").json()
    assert p["profiles"][0]["profile"] == "VTOL-01" and p["active_profile"] == "VTOL-01"


def test_diff_upload_flow(client):
    d = client.post("/api/presets/diff", json={"profile": "VTOL-01"}).json()
    assert d["valid"] and d["summary"]["change"] > 10 and d["summary"]["unknown"] == 3
    # upload tanpa token ditolak
    assert client.post("/api/presets/upload", json={"profile": "VTOL-01", "token": "x"}).status_code == 403
    r = client.post("/api/presets/upload", json={"profile": "VTOL-01", "token": tok(client, "upload_params")})
    assert r.status_code == 200, r.text
    job = wait_job(client, r.json()["job"])
    assert job["status"] == "done" and job["report"]["result"] == "hijau"
    d2 = client.post("/api/presets/diff", json={"profile": "VTOL-01", "refresh": True}).json()
    assert d2["summary"]["change"] == 0 and d2["summary"]["unknown"] == 0
    hist = client.get("/api/history/VTOL-01").json()["entries"]
    assert {e["kind"] for e in hist} == {"snapshot", "laporan"}


def test_upload_blocked_when_armed(client):
    client.conn.state.armed = True
    r = client.post("/api/presets/upload", json={"profile": "VTOL-01", "token": tok(client, "upload_params")})
    assert r.status_code == 409


def test_arm_requires_green_checklist_and_override_needs_double_confirm(client):
    r = client.post("/api/action/arm", json={"token": tok(client, "arm")})
    assert r.status_code == 409 and "Checklist" in r.json()["detail"]
    r = client.post("/api/action/arm", json={"token": tok(client, "arm"), "override": True})
    assert r.status_code == 403  # override tanpa token kedua
    r = client.post("/api/action/arm", json={"token": tok(client, "arm"), "override": True,
                                              "override_token": tok(client, "arm_override")})
    assert r.status_code == 200 and client.conn.state.armed


def test_rtl_one_click_and_disarm_blocked_in_flight(client):
    s = client.conn.state
    s.armed, s.alt_rel = True, 12.0
    assert client.post("/api/action/rtl").status_code == 200
    assert ("mode", "RTL") in client.conn.commands
    r = client.post("/api/action/disarm", json={"token": tok(client, "disarm")})
    assert r.status_code == 409
    r = client.post("/api/action/disarm", json={"token": tok(client, "emergency_disarm"), "emergency": True,
                                                 "token2": tok(client, "emergency_disarm_2")})
    assert r.status_code == 200 and ("disarm", True) in client.conn.commands


def test_servo_test_only_disarmed_and_marks_tested(client):
    r = client.post("/api/action/servo-test", json={"position": "open", "token": tok(client, "servo_test")})
    assert r.status_code == 200 and r.json()["pwm"] == 1900
    r = client.post("/api/action/servo-test", json={"position": "close", "token": tok(client, "servo_test")})
    assert r.json()["pwm"] == 1100
    ck = {i["id"]: i for i in client.get("/api/checklist").json()["items"]}
    assert ck["drop"]["ok"]
    client.conn.state.armed = True
    r = client.post("/api/action/servo-test", json={"position": "open", "token": tok(client, "servo_test")})
    assert r.status_code == 409


def test_mission_validate_upload_verify(client):
    client.conn.state.home_lat, client.conn.state.home_lon = off(0, 0)
    m = template().model_dump()
    v = client.post("/api/mission/validate", json=m).json()
    assert v["ok"] and v["items"]
    r = client.post("/api/mission/upload", json=m)
    assert r.status_code == 200 and r.json()["verified"], r.text
    assert client.get("/api/mission").json()["matches_plan"] is True
    bad = template()
    bad.items[1].alt = 500
    assert client.post("/api/mission/upload", json=bad.model_dump()).status_code == 400


def test_save_to_preset(client, presets_dir):
    client.get("/api/params?refresh=true")
    r = client.post("/api/presets/save", json={"layer": "unit-vtol-01", "items": [
        {"name": "ANGLE_MAX", "status": "dites", "alasan": "terbang stabil", "log": "LR-2027-03-01", "value": 3500}]})
    assert r.status_code == 200, r.text
    assert "ANGLE_MAX" in (presets_dir / "units" / "unit-vtol-01.yaml").read_text(encoding="utf-8")
    r = client.post("/api/presets/save", json={"layer": "unit-vtol-01", "items": [
        {"name": "ANGLE_MAX", "status": "final", "alasan": "x", "log": "LR-1"}]})
    assert r.status_code == 400


def test_websocket_sends_telemetry(client):
    with client.websocket_connect("/ws/telemetry") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "telemetry" and "vehicle" in msg and "checklist" in msg


def test_session_log_written(client, tmp_path):
    client.post("/api/action/rtl")
    entries = client.get("/api/logs/recent").json()["entries"]
    assert any(e["kind"] == "rtl" for e in entries)
    assert list((tmp_path / "logs" / "sessions").glob("*.jsonl"))


# ---------------------------------------------------------------- P-10 editor preset
def test_layer_editor_api(client):
    g = client.get("/api/presets/layer/unit-vtol-01").json()
    assert g["kind"] == "unit" and "VTOL-01" in g["used_by"] and g["params"][0]["name"] == "SYSID_THISMAV"
    assert g["params"][0]["meta"]["display"]
    body = {"hash": g["hash"], "upserts": [{"name": "ATC_RAT_PIT_P", "value": 0.09, "status": "awal",
                                           "alasan": "titik awal"}]}
    r = client.put("/api/presets/layer/unit-vtol-01", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == ["ATC_RAT_PIT_P"]
    # hash lama → konflik
    assert client.put("/api/presets/layer/unit-vtol-01", json=body).status_code == 409
    # merge profil ikut berubah
    m = client.get("/api/presets/merged/VTOL-01").json()["merged"]["params"]
    assert m["ATC_RAT_PIT_P"]["layer"] == "unit-vtol-01"
    # aturan: denylist ditolak dengan pesan jelas
    g = client.get("/api/presets/layer/unit-vtol-01").json()
    bad = {"hash": g["hash"], "upserts": [{"name": "COMPASS_OFS_X", "value": 1, "status": "awal", "alasan": "x"}]}
    r = client.put("/api/presets/layer/unit-vtol-01", json=bad)
    assert r.status_code == 400 and "denylist" in r.json()["detail"]["message"]
    # mode YAML
    raw = g["raw"].replace("value: 0.09", "value: 0.1")
    r = client.put("/api/presets/layer/unit-vtol-01/raw", json={"hash": g["hash"], "text": raw})
    assert r.status_code == 200 and r.json()["changed"] == ["ATC_RAT_PIT_P"]
    kinds = [e["kind"] for e in client.get("/api/logs/recent").json()["entries"]]
    assert kinds.count("preset_edit") == 2
    assert client.get("/api/presets/layer/tidak-ada").status_code in (400, 404)


# ---------------------------------------------------------------- L-02 ekspor log riset
def test_log_summary_and_export(client):
    ctx = client.app.state.ctx
    st = client.conn.state
    st.lat, st.lon, st.mode, st.fix_type, st.battery_v = -6.5, 106.7, "GUIDED", 6, 16.4
    ctx.record_tick()
    st.armed = True
    st.alt_rel = 5.0
    ctx.record_tick()
    st.servo[9] = 1900  # drop otomatis
    ctx.record_tick()
    st.armed = False
    ctx.record_tick()
    s = client.get("/api/logs/summary").json()
    assert s["current"] and len(s["flights"]) == 1 and len(s["flights"][0]["drops"]) == 1
    assert s["suggested_id"].startswith("LR-") and s["unit"] == "VTOL-01"
    r = client.post("/api/logs/export", json={"judul": "Uji API", "solusi": "ganti servo"}).json()
    assert r["filename"].startswith("LR-") and "## Solusi\n\nganti servo" in r["markdown"]
    assert client.get("/api/logs/summary", params={"file": "../../etc.jsonl"}).status_code == 404
