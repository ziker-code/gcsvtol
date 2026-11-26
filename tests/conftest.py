from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from krti_gcs.presets.metadata import load_metadata
from krti_gcs.presets.service import PresetService
from krti_gcs.presets.store import PresetStore

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def presets_dir(tmp_path: Path) -> Path:
    """Salinan folder presets/ repo agar tes boleh mengubahnya."""
    dst = tmp_path / "presets"
    shutil.copytree(ROOT / "presets", dst)
    return dst


@pytest.fixture
def store(presets_dir: Path) -> PresetStore:
    return PresetStore.load(presets_dir)


@pytest.fixture
def service(store: PresetStore) -> PresetService:
    return PresetService(store, "4.6.3")


@pytest.fixture(scope="session")
def meta():
    return load_metadata("4.6.3")


def drone_params_for(service: PresetService, profile: str = "VTOL-01", extra: dict | None = None) -> dict:
    """Parameter drone 'kosong' (sesudah kalibrasi): semua parameter preset ada tapi nilainya default 0,
    ditambah nilai kalibrasi yang tidak boleh berubah."""
    merged = service.assemble(profile).merged
    params = {n: 0.0 for n in merged.params}
    params.update({"COMPASS_OFS_X": 12.0, "COMPASS_OFS_Y": -40.0, "INS_ACCOFFS_X": 0.05, "RC1_MIN": 1000.0,
                   "STAT_RUNTIME": 1234.0})
    # INS_HNTCH_* (selain ENABLE) belum muncul sebelum notch aktif.
    for n in ("INS_HNTCH_MODE", "INS_HNTCH_FREQ", "INS_HNTCH_BW"):
        params.pop(n, None)
    params.update(extra or {})
    return params
