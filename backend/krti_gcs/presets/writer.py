""""Simpan ke preset" dari drone (PRD P-09, skenario 2).

Menulis nilai parameter drone ke satu lapisan (biasanya lapisan Unit) dengan status, alasan,
dan ID log riset. Komentar & urutan di file YAML dipertahankan (ruamel.yaml round-trip).
Setelah disimpan, commit perubahan ke Git agar bisa direview (status final hanya lewat review).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from .denylist import Denylist
from .models import ParamStatus, PresetLayer


@dataclass
class SaveItem:
    name: str
    value: float
    status: ParamStatus
    alasan: str
    log: str | None = None


class SaveRejected(Exception):
    pass


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 120
    return y


def _num(v: float):
    return int(v) if float(v).is_integer() else float(v)


def save_to_layer(path: Path, items: list[SaveItem], denylist: Denylist) -> list[str]:
    """Tulis item ke file lapisan. Kembalikan daftar nama yang berubah.

    Aturan PRD 5.6:
    - status 'final' tidak boleh diset dari aplikasi (hanya lewat review Git oleh ketua riset).
    - status 'dites' wajib menyertakan ID log riset.
    - parameter denylist ditolak.
    """
    for it in items:
        if denylist.is_denied(it.name):
            raise SaveRejected(f"{it.name} ada di denylist - tidak boleh disimpan ke preset")
        if it.status == ParamStatus.final:
            raise SaveRejected("status 'final' hanya boleh diberikan lewat review Git oleh ketua riset")
        if it.status == ParamStatus.dites and not (it.log and it.log.strip()):
            raise SaveRejected(f"{it.name}: status 'dites' wajib menyertakan ID log riset")
        if not it.alasan.strip():
            raise SaveRejected(f"{it.name}: alasan wajib diisi")

    y = _yaml()
    data = y.load(path.read_text(encoding="utf-8"))
    params = data.get("params")
    if params is None:
        params = CommentedMap()
        data["params"] = params
    changed = []
    for it in items:
        entry = params.get(it.name)
        if entry is None:
            entry = CommentedMap()
            params[it.name] = entry
        entry["value"] = _num(it.value)
        entry["status"] = it.status.value
        entry["alasan"] = it.alasan.strip()
        if it.log:
            entry["log"] = it.log.strip()
        changed.append(it.name)

    # Validasi skema sebelum menulis, supaya file tidak pernah rusak.
    import io
    buf = io.StringIO()
    y.dump(data, buf)
    import yaml as pyyaml
    PresetLayer.model_validate(pyyaml.safe_load(buf.getvalue()) | {"kind": data.get("kind", "unit")})
    path.write_text(buf.getvalue(), encoding="utf-8")
    return changed
