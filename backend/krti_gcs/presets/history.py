"""Riwayat snapshot & laporan per unit drone (PRD P-08, 5.5 langkah 2 & 8).

Struktur:
    history/<unit>/
      20270112-101500-sebelum.param    # format Mission Planner: NAMA,nilai
      20270112-101500-sesudah.param
      20270112-101500-laporan.json
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


def safe_name(s: str) -> str:
    s = _SAFE.sub("_", s.strip())
    if not s or s in (".", ".."):
        raise ValueError("nama tidak valid")
    return s


def format_param_file(params: dict[str, float], header: str = "") -> str:
    lines = [f"# {line}" for line in header.splitlines() if line] if header else []
    for name in sorted(params):
        v = params[name]
        lines.append(f"{name},{int(v) if float(v).is_integer() else repr(float(v))}")
    return "\n".join(lines) + "\n"


def parse_param_file(text: str) -> dict[str, float]:
    """Baca .param (Mission Planner: 'NAMA,nilai' atau 'NAMA nilai'; komentar '#')."""
    out: dict[str, float] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = re.split(r"[,\s\t]+", line)
        if len(parts) < 2:
            continue
        try:
            out[parts[0].strip()] = float(parts[1])
        except ValueError:
            continue
    return out


class History:
    def __init__(self, root: Path):
        self.root = root

    def unit_dir(self, unit: str) -> Path:
        d = self.root / safe_name(unit)
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def stamp() -> str:
        return datetime.now().strftime("%Y%m%d-%H%M%S")

    def save_snapshot(self, unit: str, stamp: str, label: str, params: dict[str, float], header: str = "") -> Path:
        path = self.unit_dir(unit) / f"{stamp}-{safe_name(label)}.param"
        path.write_text(format_param_file(params, header), encoding="utf-8")
        return path

    def save_report(self, unit: str, stamp: str, report: dict) -> Path:
        path = self.unit_dir(unit) / f"{stamp}-laporan.json"
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def list_entries(self, unit: str) -> list[dict]:
        d = self.root / safe_name(unit)
        if not d.exists():
            return []
        entries = []
        for f in sorted(d.iterdir(), reverse=True):
            if f.suffix not in (".param", ".json"):
                continue
            entries.append({"file": f.name, "size": f.stat().st_size,
                            "kind": "laporan" if f.suffix == ".json" else "snapshot"})
        return entries

    def read_file(self, unit: str, filename: str) -> Path:
        path = (self.root / safe_name(unit) / safe_name(filename)).resolve()
        if self.root.resolve() not in path.parents or not path.exists():
            raise FileNotFoundError(filename)
        return path

    def load_snapshot(self, unit: str, filename: str) -> dict[str, float]:
        return parse_param_file(self.read_file(unit, filename).read_text(encoding="utf-8"))

    def list_units(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir())
