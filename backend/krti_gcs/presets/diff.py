"""Diff drone vs preset (PRD P-03, 5.3, 5.5 langkah 4).

Tiap baris diff punya `action`:
- change   : nilai di drone berbeda → akan diunggah
- unknown  : parameter tidak dikenal firmware drone → ditandai merah dan DILEWATI
- denied   : parameter ada di denylist → tidak pernah diunggah
Parameter yang sama tidak dimasukkan (kecuali include_same=True).
"""
from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import asdict, dataclass

from .categories import category_of
from .denylist import Denylist
from .models import MergedPreset


def f32(x: float) -> float:
    """Bulatkan ke float32 seperti yang disimpan ArduPilot."""
    return struct.unpack("f", struct.pack("f", float(x)))[0]


def values_equal(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return False
    fa, fb = f32(a), f32(b)
    if fa == fb:
        return True
    return abs(fa - fb) <= max(1e-6, 1e-6 * max(abs(fa), abs(fb)))


@dataclass
class DiffRow:
    name: str
    category: str
    action: str
    old: float | None
    new: float
    layer: str
    status: str | None
    alasan: str
    log: str | None
    reboot: bool
    overridden: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def compute_diff(
    merged: MergedPreset,
    drone_params: dict[str, float],
    denylist: Denylist,
    include_same: bool = False,
) -> list[DiffRow]:
    rows: list[DiffRow] = []
    for name, p in merged.params.items():
        old = drone_params.get(name)
        if denylist.is_denied(name):
            action = "denied"
        elif name not in drone_params:
            action = "unknown"
        elif values_equal(old, p.value):
            if not include_same:
                continue
            action = "same"
        else:
            action = "change"
        rows.append(DiffRow(
            name=name, category=category_of(name), action=action, old=old, new=p.value,
            layer=p.layer, status=p.status.value if p.status else None, alasan=p.alasan,
            log=p.log, reboot=p.reboot, overridden=p.overridden,
        ))
    rows.sort(key=lambda r: (r.category, r.name))
    return rows


def group_by_category(rows: list[DiffRow]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[r.category].append(r.to_dict())
    return dict(out)


def summarize(rows: list[DiffRow]) -> dict[str, int]:
    s = {"change": 0, "unknown": 0, "denied": 0, "same": 0, "reboot": 0}
    for r in rows:
        s[r.action] = s.get(r.action, 0) + 1
        if r.action == "change" and r.reboot:
            s["reboot"] += 1
    return s
