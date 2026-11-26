"""Penggabungan lapisan preset (PRD 5.3).

Aturan:
- Lapisan digabung dari bawah ke atas; parameter yang sama → lapisan atas menang,
  dan lapisan asal dicatat (`layer`) beserta lapisan yang ditimpa (`overridden`).
- Parameter yang tidak disebut di preset mana pun tidak disentuh di drone (tidak masuk hasil).
- Blok `gcs` digabung per field: nilai dari lapisan atas yang tidak kosong menimpa.
"""
from __future__ import annotations

from .metadata import ParamMetadata
from .models import GcsSettings, MergedParam, MergedPreset, PresetLayer, Profile


def merge_gcs(layers: list[PresetLayer]) -> GcsSettings:
    out: dict = {}
    for layer in layers:
        if layer.gcs is None:
            continue
        # exclude_unset: hanya field yang DITULIS di YAML yang ikut menimpa (bukan nilai default).
        for key, val in layer.gcs.model_dump(exclude_none=True, exclude_unset=True).items():
            if isinstance(val, dict) and isinstance(out.get(key), dict):
                out[key] = {**out[key], **val}
            else:
                out[key] = val
    return GcsSettings.model_validate(out)


def merge_layers(
    profile: Profile,
    layers: list[PresetLayer],
    metadata: ParamMetadata | None = None,
) -> MergedPreset:
    params: dict[str, MergedParam] = {}
    for layer in layers:
        for name, p in layer.params.items():
            prev = params.get(name)
            reboot = p.reboot if p.reboot is not None else bool(metadata and metadata.needs_reboot(name))
            params[name] = MergedParam(
                name=name,
                value=p.value,
                status=p.status,
                alasan=p.alasan,
                log=p.log,
                layer=layer.layer,
                overridden=(prev.overridden + [prev.layer]) if prev else [],
                reboot=reboot,
            )
    return MergedPreset(
        profile=profile.profile,
        unit=profile.unit_id,
        layers=[l.layer for l in layers],
        firmware={l.layer: l.firmware for l in layers},
        params=dict(sorted(params.items())),
        gcs=merge_gcs(layers),
    )
