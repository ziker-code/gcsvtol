"""Editor preset dari UI (PRD P-10).

Dua cara mengedit satu file lapisan:

1. ``edit_params``  - tambah / ubah / hapus parameter (form di UI). Ditulis dengan ruamel.yaml
   round-trip sehingga komentar dan urutan di file tetap terjaga.
2. ``replace_raw``  - mode Lanjutan: ganti seluruh isi file dengan teks YAML dari editor.

Keduanya menegakkan aturan yang sama dengan validator CI (PRD 5.3, 5.6):
- parameter denylist ditolak;
- status ``final`` tidak bisa diberikan dari aplikasi, dan parameter yang SUDAH ``final`` tidak
  bisa diubah/dihapus dari aplikasi (hanya lewat review Git oleh ketua riset);
- status ``dites`` wajib ID log riset; alasan wajib;
- seluruh lapisan divalidasi (rentang, read-only, kalibrasi) SEBELUM ditulis - jika ada error,
  file tidak disentuh sama sekali.

Tabrakan edit dicegah dengan hash isi file: klien mengirim hash yang ia baca; jika file sudah
berubah (diedit orang lain, git pull), penyimpanan ditolak.
"""
from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml as pyyaml
from pydantic import ValidationError
from ruamel.yaml.comments import CommentedMap

from .denylist import Denylist
from .metadata import ParamMetadata
from .models import ParamStatus, PresetLayer
from .validator import Issue, has_errors, validate_layer
from .writer import _num, _yaml


class EditRejected(Exception):
    def __init__(self, message: str, issues: list[Issue] | None = None):
        super().__init__(message)
        self.issues = issues or []


class EditConflict(Exception):
    """File berubah sejak dibaca klien."""


@dataclass
class ParamEdit:
    name: str
    value: float
    status: ParamStatus
    alasan: str
    log: str | None = None
    reboot: bool | None = None  # None = biarkan seperti di file (atau default metadata)


@dataclass
class EditResult:
    changed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)  # hanya warning (error = ditolak)
    hash: str = ""


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _check_hash(path: Path, expected: str | None) -> None:
    if expected is not None and expected != file_hash(path):
        raise EditConflict(f"{path.name} sudah berubah sejak dibuka (diedit di tempat lain?). Muat ulang dulu.")


def _final_params(data: dict | None) -> dict[str, dict]:
    params = (data or {}).get("params") or {}
    return {n: dict(p) for n, p in params.items()
            if isinstance(p, dict) and str(p.get("status")) == ParamStatus.final.value}


def _validate_text(text: str, kind: str, layer_name: str, denylist: Denylist,
                   metadata: ParamMetadata | None, target_firmware: str | None) -> tuple[PresetLayer, list[Issue]]:
    try:
        data = pyyaml.safe_load(text)
    except pyyaml.YAMLError as e:
        raise EditRejected(f"YAML tidak valid: {e}") from e
    if not isinstance(data, dict):
        raise EditRejected("isi file harus berupa mapping YAML")
    data.setdefault("kind", kind)
    try:
        layer = PresetLayer.model_validate(data)
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors())
        raise EditRejected(f"skema preset tidak valid: {msg}") from e
    if layer.kind != kind:
        raise EditRejected(f"kind '{layer.kind}' tidak boleh diubah (lapisan ini '{kind}')")
    if layer.layer != layer_name:
        raise EditRejected(f"nama lapisan tidak boleh diubah dari editor ('{layer_name}' → '{layer.layer}'); "
                           "profil merujuk nama ini")
    issues = validate_layer(layer, denylist, metadata, target_firmware)
    if has_errors(issues):
        errs = [i for i in issues if i.level == "error"]
        raise EditRejected("preset tidak valid: " + "; ".join(i.message for i in errs[:5]), errs)
    return layer, [i for i in issues if i.level != "error"]


def edit_params(path: Path, kind: str, upserts: list[ParamEdit], deletes: list[str], denylist: Denylist,
                metadata: ParamMetadata | None, target_firmware: str | None = None,
                expected_hash: str | None = None) -> EditResult:
    _check_hash(path, expected_hash)
    y = _yaml()
    data = y.load(path.read_text(encoding="utf-8"))
    params = data.get("params")
    if params is None:
        params = CommentedMap()
        data["params"] = params
    finals = _final_params(data)
    res = EditResult()

    seen: set[str] = set()
    for it in upserts:
        name = it.name.strip().upper()
        if not name:
            raise EditRejected("nama parameter kosong")
        if name in seen or name in {d.upper() for d in deletes}:
            raise EditRejected(f"{name} muncul lebih dari sekali dalam satu penyimpanan")
        seen.add(name)
        if denylist.is_denied(name):
            raise EditRejected(f"{name} ada di denylist (kalibrasi/identitas sensor) - tidak boleh masuk preset")
        if name in finals:
            raise EditRejected(f"{name} berstatus final - ubah hanya lewat review Git oleh ketua riset")
        if it.status == ParamStatus.final:
            raise EditRejected("status 'final' hanya boleh diberikan lewat review Git oleh ketua riset")
        if it.status == ParamStatus.dites and not (it.log and it.log.strip()):
            raise EditRejected(f"{name}: status 'dites' wajib menyertakan ID log riset")
        if not (it.alasan and it.alasan.strip()):
            raise EditRejected(f"{name}: alasan wajib diisi")
        if not math.isfinite(float(it.value)):
            raise EditRejected(f"{name}: nilai harus angka")

        entry = params.get(name)
        before = dict(entry) if entry is not None else None
        if entry is None:
            entry = CommentedMap()
            params[name] = entry
        entry["value"] = _num(it.value)
        entry["status"] = it.status.value
        entry["alasan"] = it.alasan.strip()
        if it.log and it.log.strip():
            entry["log"] = it.log.strip()
        elif "log" in entry:
            del entry["log"]
        if it.reboot is not None:
            entry["reboot"] = bool(it.reboot)
        if before != dict(entry):
            res.changed.append(name)

    for raw in deletes:
        name = raw.strip().upper()
        if name in finals:
            raise EditRejected(f"{name} berstatus final - hapus hanya lewat review Git oleh ketua riset")
        if name not in params:
            raise EditRejected(f"{name} tidak ada di lapisan ini")
        del params[name]
        res.deleted.append(name)

    buf = io.StringIO()
    y.dump(data, buf)
    text = buf.getvalue()
    _, res.issues = _validate_text(text, kind, str(data.get("layer")), denylist, metadata, target_firmware)
    if res.changed or res.deleted:
        path.write_text(text, encoding="utf-8")
    res.hash = file_hash(path)
    return res


def replace_raw(path: Path, kind: str, text: str, denylist: Denylist, metadata: ParamMetadata | None,
                target_firmware: str | None = None, expected_hash: str | None = None) -> EditResult:
    """Mode Lanjutan: tulis teks YAML apa adanya setelah lolos semua pemeriksaan."""
    _check_hash(path, expected_hash)
    old_text = path.read_text(encoding="utf-8")
    old = pyyaml.safe_load(old_text) or {}
    layer, warnings = _validate_text(text, kind, str(old.get("layer")), denylist, metadata, target_firmware)

    old_final = _final_params(old)
    new_params = pyyaml.safe_load(text).get("params") or {}
    for name, p in old_final.items():
        if name not in new_params:
            raise EditRejected(f"{name} berstatus final - hapus hanya lewat review Git oleh ketua riset")
        if dict(new_params[name]) != p:
            raise EditRejected(f"{name} berstatus final - ubah hanya lewat review Git oleh ketua riset")
    for name, p in layer.params.items():
        if p.status == ParamStatus.final and name not in old_final:
            raise EditRejected(f"{name}: status 'final' hanya boleh diberikan lewat review Git oleh ketua riset")

    old_params = old.get("params") or {}
    res = EditResult(issues=warnings)
    res.changed = sorted(n for n in new_params if old_params.get(n) != new_params[n])
    res.deleted = sorted(n for n in old_params if n not in new_params)
    if text != old_text:
        path.write_text(text, encoding="utf-8")
    res.hash = file_hash(path)
    return res
