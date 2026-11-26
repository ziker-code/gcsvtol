"""Skema preset (PRD 5.2) yang divalidasi dengan Pydantic.

Contoh satu lapisan:

    layer: 5in-quad-x
    kind: frame
    firmware: ArduCopter 4.6.3
    description: Drone 5 inci X, AUW ~1 kg
    params:
      FRAME_CLASS:
        value: 1
        status: final
        alasan: Quad
        reboot: true
        log: LR-2027-01-12

Selain `params`, lapisan boleh memuat blok `gcs:` (pengaturan GCS seperti ambang baterai
checklist, batas misi, dan konfigurasi drop). Blok `gcs` juga digabung dari bawah ke atas.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ParamStatus(str, Enum):
    awal = "awal"    # titik awal dari referensi, belum dites
    dites = "dites"  # sudah terbang dan tercatat di log riset
    final = "final"  # dipakai di gladi/lomba, ubah hanya lewat review


LayerKind = Literal["base", "frame", "hardware", "mission", "unit"]
LAYER_ORDER: dict[str, int] = {"base": 1, "frame": 2, "hardware": 3, "mission": 4, "unit": 5}


class PresetParam(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float
    status: ParamStatus
    alasan: str = Field(..., description="Alasan nilai ini dipilih (wajib)")
    log: str | None = Field(None, description="ID entri log riset, mis. LR-2027-01-12")
    reboot: bool | None = Field(None, description="Override: parameter butuh reboot")

    @field_validator("alasan")
    @classmethod
    def _alasan_tidak_kosong(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("alasan wajib diisi")
        return v.strip()


class DropConfig(BaseModel):
    """Konfigurasi mekanisme drop P3K (disimpan di lapisan Misi, PRD 6.6)."""

    model_config = ConfigDict(extra="forbid")

    method: Literal["servo", "gripper"] = "servo"
    servo_channel: int = Field(9, ge=1, le=16, description="Nomor output SERVOx untuk drop")
    pwm_open: int = Field(1900, ge=800, le=2200)
    pwm_close: int = Field(1100, ge=800, le=2200)
    hover_before_s: float = Field(2.0, ge=0, le=30, description="Delay/hover sebelum drop agar stabil")
    hold_open_s: float = Field(2.0, ge=0, le=30, description="Lama servo terbuka sebelum ditutup lagi")
    gripper_id: int = 1


class MissionLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_alt_m: float = 2.0
    max_alt_m: float = 50.0
    max_leg_m: float = 300.0
    min_leg_m: float = 1.0
    fence_radius_m: float | None = Field(None, description="Radius geofence dari home (m)")
    default_alt_m: float = 10.0
    default_speed_ms: float = 3.0


class GcsSettings(BaseModel):
    """Pengaturan sisi GCS yang ikut di preset. Semua opsional agar bisa digabung berlapis."""

    model_config = ConfigDict(extra="forbid")

    min_battery_v: float | None = None
    require_rtk: bool | None = None
    drop: DropConfig | None = None
    mission: MissionLimits | None = None


class PresetLayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layer: str
    kind: LayerKind | None = None
    firmware: str = Field(..., description="Versi firmware tempat preset dites, mis. 'ArduCopter 4.6.3'")
    description: str = ""
    params: dict[str, PresetParam] = Field(default_factory=dict)
    gcs: GcsSettings | None = None

    @field_validator("params")
    @classmethod
    def _nama_param_kapital(cls, v: dict[str, PresetParam]) -> dict[str, PresetParam]:
        for name in v:
            if name != name.upper() or len(name) > 16:
                raise ValueError(f"nama parameter tidak valid: {name!r} (harus kapital, maks 16 karakter)")
        return v


class Profile(BaseModel):
    """Profil drone: daftar lapisan dari bawah ke atas (PRD 5.2)."""

    model_config = ConfigDict(extra="forbid")

    profile: str
    description: str = ""
    unit: str | None = Field(None, description="Nama folder riwayat unit; default = nama profil")
    layers: list[str]

    @property
    def unit_id(self) -> str:
        return self.unit or self.profile


class MergedParam(BaseModel):
    """Satu parameter hasil penggabungan lapisan."""

    name: str
    value: float
    status: ParamStatus | None
    alasan: str
    log: str | None = None
    layer: str
    overridden: list[str] = Field(default_factory=list, description="Lapisan bawah yang ditimpa")
    reboot: bool = False


class MergedPreset(BaseModel):
    profile: str
    unit: str
    layers: list[str]
    firmware: dict[str, str]
    params: dict[str, MergedParam]
    gcs: GcsSettings
