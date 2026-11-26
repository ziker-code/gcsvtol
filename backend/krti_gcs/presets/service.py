"""Fasad Preset Engine: menggabungkan store + metadata + validator + diff untuk API dan CLI."""
from __future__ import annotations

import time
from dataclasses import dataclass

from .diff import DiffRow, compute_diff, group_by_category, summarize
from .metadata import ParamMetadata, load_metadata, parse_version
from .merge import merge_layers
from .models import MergedPreset
from .store import PresetStore
from .validator import Issue, has_errors, validate_layer


@dataclass
class AssembleResult:
    merged: MergedPreset
    issues: list[Issue]
    metadata: ParamMetadata

    @property
    def ok(self) -> bool:
        return not has_errors(self.issues)


class PresetService:
    def __init__(self, store: PresetStore, default_firmware: str):
        self.store = store
        self.default_firmware = default_firmware

    def metadata_for(self, firmware: str | None) -> ParamMetadata:
        return load_metadata(parse_version(firmware) or self.default_firmware)

    def assemble(self, profile_name: str, drone_firmware: str | None = None) -> AssembleResult:
        """Rakit preset dari profil + jalankan validasi (denylist, rentang, versi firmware)."""
        profile = self.store.get_profile(profile_name)
        layers = self.store.layers_for(profile)
        meta = self.metadata_for(drone_firmware)
        target = drone_firmware or f"ArduCopter {self.default_firmware}"
        issues: list[Issue] = []
        for layer in layers:
            issues.extend(validate_layer(layer, self.store.denylist, meta, target))
        merged = merge_layers(profile, layers, meta)
        return AssembleResult(merged, issues, meta)

    def diff(self, profile_name: str, drone_params: dict[str, float], drone_firmware: str | None,
             include_same: bool = False) -> dict:
        t0 = time.perf_counter()
        res = self.assemble(profile_name, drone_firmware)
        rows: list[DiffRow] = compute_diff(res.merged, drone_params, self.store.denylist, include_same)
        return {
            "profile": profile_name,
            "unit": res.merged.unit,
            "layers": res.merged.layers,
            "firmware_drone": drone_firmware,
            "firmware_metadata": res.metadata.firmware,
            "valid": res.ok,
            "issues": [i.to_dict() for i in res.issues],
            "summary": summarize(rows),
            "rows": [r.to_dict() for r in rows],
            "groups": group_by_category(rows),
            "total_preset_params": len(res.merged.params),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
