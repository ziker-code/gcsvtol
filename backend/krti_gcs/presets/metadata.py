"""Metadata parameter ArduPilot (rentang, satuan, butuh reboot, kalibrasi, read-only).

File JSON dibuat oleh `scripts/build_param_metadata.py` dari `apm.pdef.xml` resmi ArduPilot.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..config import PACKAGE_DIR

META_DIR = PACKAGE_DIR / "data" / "param_meta"
_VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)?)")


def parse_version(text: str | None) -> str | None:
    """Ambil '4.6.3' dari string seperti 'ArduCopter 4.6.3' atau 'ArduCopter V4.6.3 (abc)'."""
    if not text:
        return None
    m = _VERSION_RE.search(text)
    return m.group(1) if m else None


@dataclass(frozen=True)
class ParamInfo:
    name: str
    display: str = ""
    units: str = ""
    range: tuple[float, float] | None = None
    reboot: bool = False
    calibration: bool = False
    readonly: bool = False
    values: dict[str, str] | None = None
    bitmask: dict[str, str] | None = None
    increment: float | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "display": self.display,
            "units": self.units,
            "range": list(self.range) if self.range else None,
            "reboot": self.reboot,
            "calibration": self.calibration,
            "readonly": self.readonly,
            "values": self.values,
            "bitmask": self.bitmask,
        }


class ParamMetadata:
    def __init__(self, firmware: str, raw: dict[str, dict]):
        self.firmware = firmware
        self._raw = raw

    def __contains__(self, name: str) -> bool:
        return name in self._raw

    def __len__(self) -> int:
        return len(self._raw)

    def get(self, name: str) -> ParamInfo | None:
        e = self._raw.get(name)
        if e is None:
            return None
        r = e.get("r")
        return ParamInfo(
            name=name,
            display=e.get("d", ""),
            units=e.get("u", ""),
            range=(r[0], r[1]) if r else None,
            reboot=bool(e.get("reboot")),
            calibration=bool(e.get("cal")),
            readonly=bool(e.get("ro")),
            values=e.get("v"),
            bitmask=e.get("b"),
            increment=e.get("inc"),
        )

    def needs_reboot(self, name: str) -> bool:
        e = self._raw.get(name)
        return bool(e and e.get("reboot"))


def available_versions(meta_dir: Path = META_DIR) -> list[str]:
    out = []
    for f in sorted(meta_dir.glob("ArduCopter-*.json")):
        out.append(f.stem.split("-", 1)[1])
    return out


@lru_cache(maxsize=8)
def load_metadata(version: str, meta_dir: Path = META_DIR) -> ParamMetadata:
    """Muat metadata untuk versi tertentu. Jika versi persis tidak ada, pakai versi
    dengan major.minor sama; jika tetap tidak ada, pakai versi terbaru yang tersedia."""
    versions = available_versions(meta_dir)
    if not versions:
        raise FileNotFoundError(f"Tidak ada metadata parameter di {meta_dir}")
    chosen = version if version in versions else None
    if chosen is None:
        mm = ".".join(version.split(".")[:2])
        same = [v for v in versions if v.startswith(mm + ".")]
        chosen = same[-1] if same else versions[-1]
    data = json.loads((meta_dir / f"ArduCopter-{chosen}.json").read_text(encoding="utf-8"))
    return ParamMetadata(data.get("firmware", f"ArduCopter {chosen}"), data["params"])
