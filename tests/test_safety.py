"""Unit test checklist pra-terbang (G-04) dan token konfirmasi (G-03)."""
from __future__ import annotations

import time

import pytest

from krti_gcs.connection.state import StatusText, VehicleState
from krti_gcs.safety.checklist import DropStatus, MissionStatus, all_ok, evaluate
from krti_gcs.safety.confirm import ConfirmTokens, TokenError


def ready(service):
    merged = service.assemble("VTOL-01").merged
    params = {n: p.value for n, p in merged.params.items()}
    state = VehicleState(link="connected", fix_type=6, satellites=18, hdop=0.6, battery_v=16.4, prearm_ok=True)
    state.servo[9] = 1100
    mission = MissionStatus(planned_count=12, uploaded_count=12, verified=True)
    drop = DropStatus(tested=True, last_pwm=1100)
    return state, params, merged, mission, drop


def check(service, store, mutate=None, no_rtk=False):
    state, params, merged, mission, drop = ready(service)
    if mutate:
        mutate(state, params, mission, drop)
    items = evaluate(state, params, merged, store.denylist, mission, drop, no_rtk)
    return {i.id: i for i in items}, all_ok(items)


def test_all_green(service, store):
    items, ok = check(service, store)
    assert ok, {k: v.detail for k, v in items.items() if not v.ok}


@pytest.mark.parametrize("name,mutate,failed", [
    ("GPS dicabut", lambda s, p, m, d: setattr(s, "fix_type", 0), "gps"),
    ("RTK float", lambda s, p, m, d: setattr(s, "fix_type", 5), "gps"),
    ("preset diubah", lambda s, p, m, d: p.__setitem__("ANGLE_MAX", 4500), "params"),
    ("baterai rendah", lambda s, p, m, d: setattr(s, "battery_v", 14.0), "battery"),
    ("failsafe GCS mati", lambda s, p, m, d: p.__setitem__("FS_GCS_ENABLE", 0), "failsafe"),
    ("misi belum verifikasi", lambda s, p, m, d: setattr(m, "verified", False), "mission"),
    ("servo belum diuji", lambda s, p, m, d: setattr(d, "tested", False), "drop"),
    ("servo terbuka", lambda s, p, m, d: s.servo.__setitem__(9, 1900), "drop"),
    ("prearm error", lambda s, p, m, d: s.statustext.append(StatusText(time.time(), 2, "PreArm: Compass not calibrated")),
     "prearm"),
])
def test_checklist_rejects_arm(service, store, name, mutate, failed):
    """Kriteria G-04: checklist menolak arm saat salah satu syarat sengaja dibuat gagal."""
    items, ok = check(service, store, mutate)
    assert not ok and not items[failed].ok, name


def test_no_rtk_mode_accepts_3d(service, store):
    items, ok = check(service, store, lambda s, p, m, d: setattr(s, "fix_type", 3), no_rtk=True)
    assert ok


def test_tokens_single_use_bound_and_expire():
    t = ConfirmTokens(ttl=0.2)
    tok = t.issue("arm")
    with pytest.raises(TokenError):
        t.consume("drop", tok)          # salah aksi → token hangus
    tok = t.issue("arm")
    t.consume("arm", tok)
    with pytest.raises(TokenError):
        t.consume("arm", tok)           # sekali pakai
    tok = t.issue("arm")
    time.sleep(0.3)
    with pytest.raises(TokenError):
        t.consume("arm", tok)           # kedaluwarsa
    with pytest.raises(TokenError):
        t.issue("rtl")                  # RTL tidak butuh token
