"""CLI Preset Engine (dipakai di CI dan oleh anggota yang lebih suka terminal).

    krti-presets validate               # validasi semua lapisan & profil (exit 1 jika ada error)
    krti-presets merged VTOL-01         # tampilkan hasil penggabungan profil
    krti-presets diff VTOL-01 drone.param   # diff preset vs file .param hasil unduhan drone

Atau tanpa instalasi:  python -m krti_gcs.presets.cli validate
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..config import Settings
from .history import parse_param_file
from .metadata import load_metadata
from .service import PresetService
from .store import PresetStore
from .validator import validate_layer


def _service(presets: str | None) -> PresetService:
    s = Settings()
    root = Path(presets) if presets else s.presets_dir
    return PresetService(PresetStore.load(root), s.default_firmware)


def cmd_validate(svc: PresetService, strict: bool) -> int:
    store = svc.store
    meta = load_metadata(svc.default_firmware)
    n_err = n_warn = 0
    for e in store.errors:
        print(f"ERROR  {e}")
        n_err += 1
    total = with_reason = 0
    for name, ll in store.layers.items():
        for i in validate_layer(ll.layer, store.denylist, meta, f"ArduCopter {svc.default_firmware}"):
            tag = "ERROR " if i.level == "error" else "WARN  "
            print(f"{tag} [{name}] {i.param or ''} {i.code}: {i.message}")
            n_err += i.level == "error"
            n_warn += i.level == "warning"
        for p in ll.layer.params.values():
            total += 1
            with_reason += bool(p.alasan and p.status)
    for pname, (prof, path) in store.profiles.items():
        missing = [l for l in prof.layers if l not in store.layers]
        if missing:
            print(f"ERROR  profil {pname}: lapisan tidak ada: {', '.join(missing)}")
            n_err += 1
    pct = 100.0 * with_reason / total if total else 100.0
    print(f"\n{len(store.layers)} lapisan, {len(store.profiles)} profil, {total} parameter, "
          f"{pct:.0f}% punya alasan+status. {n_err} error, {n_warn} peringatan.")
    return 1 if n_err or (strict and n_warn) else 0


def cmd_merged(svc: PresetService, profile: str) -> int:
    res = svc.assemble(profile)
    print(f"Profil {profile} (unit {res.merged.unit}); lapisan: {' > '.join(res.merged.layers)}")
    for p in res.merged.params.values():
        over = f" (menimpa {', '.join(p.overridden)})" if p.overridden else ""
        rb = " [reboot]" if p.reboot else ""
        print(f"  {p.name:<18} {p.value:<10g} {p.status.value if p.status else '-':<6} {p.layer}{over}{rb}")
    for i in res.issues:
        print(f"  {i.level.upper()}: {i.message}")
    return 0 if res.ok else 1


def cmd_diff(svc: PresetService, profile: str, param_file: str) -> int:
    drone = parse_param_file(Path(param_file).read_text(encoding="utf-8"))
    d = svc.diff(profile, drone, None)
    for r in d["rows"]:
        old = "-" if r["old"] is None else f"{r['old']:g}"
        print(f"  [{r['action']:<7}] {r['category']:<24} {r['name']:<18} {old} -> {r['new']:g}  ({r['layer']})")
    print(f"Ringkasan: {d['summary']}  ({d['elapsed_ms']} ms)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="krti-presets", description="Preset Engine KRTI GCS")
    ap.add_argument("--presets", help="folder preset (default: ./presets)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="validasi semua preset")
    v.add_argument("--strict", action="store_true", help="peringatan juga dianggap gagal")
    m = sub.add_parser("merged", help="tampilkan hasil penggabungan profil")
    m.add_argument("profile")
    d = sub.add_parser("diff", help="diff profil vs file .param")
    d.add_argument("profile")
    d.add_argument("param_file")
    args = ap.parse_args(argv)
    svc = _service(args.presets)
    if args.cmd == "validate":
        return cmd_validate(svc, args.strict)
    if args.cmd == "merged":
        return cmd_merged(svc, args.profile)
    return cmd_diff(svc, args.profile, args.param_file)


if __name__ == "__main__":
    sys.exit(main())
