"""Validasi preset (PRD P-04, P-07, 5.3, 5.6).

Pemeriksaan per lapisan (dipakai juga di CI lewat `krti-presets validate`):
- E_DENYLIST   : parameter di denylist tidak boleh ada di preset (error)
- E_READONLY   : parameter read-only menurut metadata (error)
- E_CALIBRATION: parameter hasil kalibrasi menurut metadata (error)
- E_RANGE      : nilai di luar rentang metadata (error)
- E_LOG        : status dites/final wajib punya ID log riset (error)
- W_UNKNOWN    : parameter tidak dikenal metadata versi firmware (warning)
- W_VALUES     : nilai tidak ada di daftar pilihan (enum) metadata (warning)
- W_FIRMWARE   : versi firmware lapisan berbeda dengan target (warning)
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Literal

from .denylist import Denylist
from .metadata import ParamMetadata, parse_version
from .models import ParamStatus, PresetLayer

Level = Literal["error", "warning"]


@dataclass
class Issue:
    level: Level
    code: str
    message: str
    layer: str | None = None
    param: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def validate_layer(
    layer: PresetLayer,
    denylist: Denylist,
    metadata: ParamMetadata | None,
    target_firmware: str | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    L = layer.layer

    lv = parse_version(layer.firmware)
    tv = parse_version(target_firmware) if target_firmware else None
    if tv and lv and lv != tv:
        issues.append(Issue("warning", "W_FIRMWARE",
                            f"lapisan dites di firmware {lv}, drone/target {tv}", L))

    for name, p in layer.params.items():
        pat = denylist.match(name)
        if pat:
            issues.append(Issue("error", "E_DENYLIST",
                                f"{name} cocok denylist '{pat}' (kalibrasi/identitas sensor per unit)", L, name))
            continue
        if p.status in (ParamStatus.dites, ParamStatus.final) and not (p.log and p.log.strip()):
            issues.append(Issue("error", "E_LOG",
                                f"{name}: status '{p.status.value}' wajib menyertakan ID log riset", L, name))
        if not math.isfinite(p.value):
            issues.append(Issue("error", "E_RANGE", f"{name}: nilai bukan angka hingga", L, name))
            continue
        if metadata is None:
            continue
        info = metadata.get(name)
        if info is None:
            issues.append(Issue("warning", "W_UNKNOWN",
                                f"{name} tidak dikenal metadata {metadata.firmware}", L, name))
            continue
        if info.readonly:
            issues.append(Issue("error", "E_READONLY", f"{name} bersifat read-only", L, name))
        if info.calibration:
            issues.append(Issue("error", "E_CALIBRATION",
                                f"{name} adalah hasil kalibrasi; tambahkan ke denylist / hapus dari preset", L, name))
        if info.range:
            lo, hi = info.range
            if not (lo <= p.value <= hi):
                issues.append(Issue("error", "E_RANGE",
                                    f"{name}={p.value:g} di luar rentang [{lo:g}, {hi:g}] {info.units}".strip(), L, name))
        # Daftar pilihan berisi pecahan (mis. MOT_SPIN_ARM 0.0/0.1/0.2) hanya saran → tidak dicek.
        if info.values and not info.bitmask and all(k.lstrip("-").isdigit() for k in info.values):
            key = str(int(p.value)) if float(p.value).is_integer() else str(p.value)
            if key not in info.values:
                issues.append(Issue("warning", "W_VALUES",
                                    f"{name}={p.value:g} tidak ada di daftar pilihan metadata", L, name))
    return issues


def has_errors(issues: list[Issue]) -> bool:
    return any(i.level == "error" for i in issues)
