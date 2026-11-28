"""Tes editor preset (P-10): aturan final/denylist/log, validasi sebelum tulis, hash, komentar terjaga."""
from __future__ import annotations

import pytest

from krti_gcs.presets.editor import EditConflict, EditRejected, ParamEdit, edit_params, file_hash, replace_raw
from krti_gcs.presets.models import ParamStatus
from krti_gcs.presets.store import PresetStore

S = ParamStatus


def unit(store):
    lay = store.get_layer("unit-vtol-01")
    return lay.path


def with_final(path):
    """Tambahkan satu parameter berstatus final (seolah sudah lewat review Git)."""
    text = path.read_text(encoding="utf-8")
    text += ("  ATC_RAT_RLL_P:\n    value: 0.1\n    status: final\n    alasan: dipakai gladi\n"
             "    log: LR-2027-05-01\n")
    path.write_text(text, encoding="utf-8")


def test_add_update_delete_keeps_comments(store, meta):
    p = unit(store)
    h = file_hash(p)
    r = edit_params(p, "unit", [ParamEdit("atc_rat_pit_p", 0.09, S.awal, "titik awal pitch")], [],
                    store.denylist, meta, None, h)
    assert r.changed == ["ATC_RAT_PIT_P"] and r.hash != h
    text = p.read_text(encoding="utf-8")
    assert "# Lapisan 5 (atas)" in text and "ATC_RAT_PIT_P" in text
    # ubah nilai
    r = edit_params(p, "unit", [ParamEdit("ATC_RAT_PIT_P", 0.1, S.dites, "hasil tuning", "LR-2027-02-01")], [],
                    store.denylist, meta, None, r.hash)
    assert r.changed == ["ATC_RAT_PIT_P"]
    layer = PresetStore.load(store.root).get_layer("unit-vtol-01").layer
    assert layer.params["ATC_RAT_PIT_P"].value == 0.1 and layer.params["ATC_RAT_PIT_P"].log == "LR-2027-02-01"
    # hapus
    r = edit_params(p, "unit", [], ["ATC_RAT_PIT_P"], store.denylist, meta, None, r.hash)
    assert r.deleted == ["ATC_RAT_PIT_P"]
    assert "ATC_RAT_PIT_P" not in PresetStore.load(store.root).get_layer("unit-vtol-01").layer.params


def test_back_to_awal_removes_log(store, meta):
    p = unit(store)
    r = edit_params(p, "unit", [ParamEdit("ATC_RAT_PIT_P", 0.1, S.dites, "x", "LR-1")], [], store.denylist, meta)
    edit_params(p, "unit", [ParamEdit("ATC_RAT_PIT_P", 0.1, S.awal, "x", "")], [], store.denylist, meta, None, r.hash)
    assert "LR-1" not in p.read_text(encoding="utf-8")


@pytest.mark.parametrize("edit, msg", [
    (ParamEdit("COMPASS_OFS_X", 1, S.awal, "x"), "denylist"),
    (ParamEdit("ATC_RAT_PIT_P", 0.1, S.final, "x", "LR-1"), "final"),
    (ParamEdit("ATC_RAT_PIT_P", 0.1, S.dites, "x"), "log riset"),
    (ParamEdit("ATC_RAT_PIT_P", 0.1, S.awal, "  "), "alasan"),
    (ParamEdit("ATC_RAT_PIT_P", 99, S.awal, "x"), "rentang"),
    (ParamEdit("BARO1_DEVID", 1, S.awal, "x"), "read-only"),
])
def test_rejected_and_file_untouched(store, meta, edit, msg):
    p = unit(store)
    before = p.read_text(encoding="utf-8")
    with pytest.raises(EditRejected, match=msg):
        edit_params(p, "unit", [edit], [], store.denylist, meta)
    assert p.read_text(encoding="utf-8") == before


def test_final_params_locked(store, meta):
    p = unit(store)
    with_final(p)
    with pytest.raises(EditRejected, match="final"):
        edit_params(p, "unit", [ParamEdit("ATC_RAT_RLL_P", 0.2, S.awal, "x")], [], store.denylist, meta)
    with pytest.raises(EditRejected, match="final"):
        edit_params(p, "unit", [], ["ATC_RAT_RLL_P"], store.denylist, meta)
    # parameter lain tetap bisa diedit
    edit_params(p, "unit", [ParamEdit("ATC_RAT_PIT_P", 0.1, S.awal, "x")], [], store.denylist, meta)


def test_hash_conflict(store, meta):
    p = unit(store)
    h = file_hash(p)
    p.write_text(p.read_text(encoding="utf-8") + "# diedit orang lain\n", encoding="utf-8")
    with pytest.raises(EditConflict):
        edit_params(p, "unit", [ParamEdit("ATC_RAT_PIT_P", 0.1, S.awal, "x")], [], store.denylist, meta, None, h)


def test_raw_edit(store, meta):
    p = unit(store)
    text = p.read_text(encoding="utf-8").replace("value: 1\n", "value: 2\n")
    r = replace_raw(p, "unit", text, store.denylist, meta, None, file_hash(p))
    assert r.changed == ["SYSID_THISMAV"]
    assert PresetStore.load(store.root).get_layer("unit-vtol-01").layer.params["SYSID_THISMAV"].value == 2


@pytest.mark.parametrize("mutate, msg", [
    (lambda t: t + "  COMPASS_OFS_X:\n    value: 1\n    status: awal\n    alasan: x\n", "denylist"),
    (lambda t: t.replace("layer: unit-vtol-01", "layer: unit-baru"), "nama lapisan"),
    (lambda t: t.replace("kind: unit", "kind: base"), "kind"),
    (lambda t: t + "  : [rusak\n", "YAML"),
    (lambda t: t.replace("status: awal", "status: final\n    log: LR-1"), "final"),
    (lambda t: t.replace("alasan: ID MAVLink", "alasann: ID MAVLink"), "skema"),
])
def test_raw_rejected(store, meta, mutate, msg):
    p = unit(store)
    before = p.read_text(encoding="utf-8")
    with pytest.raises(EditRejected, match=msg):
        replace_raw(p, "unit", mutate(before), store.denylist, meta)
    assert p.read_text(encoding="utf-8") == before


def test_raw_cannot_touch_final(store, meta):
    p = unit(store)
    with_final(p)
    text = p.read_text(encoding="utf-8")
    with pytest.raises(EditRejected, match="final"):
        replace_raw(p, "unit", text.replace("value: 0.1", "value: 0.2"), store.denylist, meta)
    with pytest.raises(EditRejected, match="final"):
        replace_raw(p, "unit", text.split("  ATC_RAT_RLL_P:")[0], store.denylist, meta)
    # komentar boleh ditambah walau ada parameter final
    replace_raw(p, "unit", text + "# catatan\n", store.denylist, meta)
