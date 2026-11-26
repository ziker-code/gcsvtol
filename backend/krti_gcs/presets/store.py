"""Pemuat file preset dari repo (PRD 7.2):

    presets/
      base/*.yaml  frame/*.yaml  hardware/*.yaml  mission/*.yaml  units/*.yaml
      profiles/*.yaml
      denylist.yaml
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from .denylist import Denylist
from .models import PresetLayer, Profile

LAYER_DIRS: dict[str, str] = {
    "base": "base",
    "frame": "frame",
    "hardware": "hardware",
    "mission": "mission",
    "units": "unit",
}


class PresetError(Exception):
    """Kesalahan saat memuat preset (file rusak, skema salah, lapisan tidak ada)."""


@dataclass
class LoadedLayer:
    layer: PresetLayer
    path: Path


@dataclass
class PresetStore:
    root: Path
    layers: dict[str, LoadedLayer] = field(default_factory=dict)
    profiles: dict[str, tuple[Profile, Path]] = field(default_factory=dict)
    denylist: Denylist = field(default_factory=Denylist)
    errors: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, root: Path) -> "PresetStore":
        store = cls(root=root)
        store.reload()
        return store

    def reload(self) -> None:
        self.layers.clear()
        self.profiles.clear()
        self.errors.clear()
        self.denylist = Denylist.load(self.root / "denylist.yaml")
        for folder, kind in LAYER_DIRS.items():
            for path in sorted((self.root / folder).glob("*.y*ml")):
                try:
                    data = _read_yaml(path)
                    data.setdefault("kind", kind)
                    layer = PresetLayer.model_validate(data)
                except (PresetError, ValidationError) as e:
                    self.errors.append(f"{path.relative_to(self.root)}: {_fmt_err(e)}")
                    continue
                if layer.kind != kind:
                    self.errors.append(
                        f"{path.relative_to(self.root)}: kind '{layer.kind}' tidak sesuai folder '{folder}' ({kind})"
                    )
                if layer.layer in self.layers:
                    self.errors.append(f"{path.relative_to(self.root)}: nama lapisan '{layer.layer}' duplikat")
                    continue
                self.layers[layer.layer] = LoadedLayer(layer, path)
        for path in sorted((self.root / "profiles").glob("*.y*ml")):
            try:
                prof = Profile.model_validate(_read_yaml(path))
            except (PresetError, ValidationError) as e:
                self.errors.append(f"{path.relative_to(self.root)}: {_fmt_err(e)}")
                continue
            self.profiles[prof.profile] = (prof, path)

    def get_profile(self, name: str) -> Profile:
        if name not in self.profiles:
            raise PresetError(f"Profil '{name}' tidak ditemukan")
        return self.profiles[name][0]

    def get_layer(self, name: str) -> LoadedLayer:
        if name not in self.layers:
            raise PresetError(f"Lapisan '{name}' tidak ditemukan")
        return self.layers[name]

    def layers_for(self, profile: Profile) -> list[PresetLayer]:
        missing = [n for n in profile.layers if n not in self.layers]
        if missing:
            raise PresetError(f"Profil '{profile.profile}' menyebut lapisan yang tidak ada: {', '.join(missing)}")
        return [self.layers[n].layer for n in profile.layers]


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise PresetError(f"YAML tidak valid: {e}") from e
    if not isinstance(data, dict):
        raise PresetError("isi file harus berupa mapping YAML")
    return data


def _fmt_err(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors())
    return str(e)
