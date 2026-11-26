"""Konversi metadata parameter ArduPilot (apm.pdef.xml) ke JSON ringkas untuk KRTI GCS.

Pemakaian:
    python scripts/build_param_metadata.py --version 4.6.3
    python scripts/build_param_metadata.py --xml path/ke/apm.pdef.xml --version 4.6.3

Tanpa --xml, file diunduh dari:
    https://autotest.ardupilot.org/Parameters/versioned/Copter/stable-<versi>/apm.pdef.xml

Hasil: backend/krti_gcs/data/param_meta/ArduCopter-<versi>.json
Format per parameter: {"d": display, "u": units, "r": [lo, hi], "reboot": true, "cal": true,
"ro": true, "v": {"1": "Quad"}, "b": {"0": "bit"}, "inc": 0.01}
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "backend" / "krti_gcs" / "data" / "param_meta"
URL = "https://autotest.ardupilot.org/Parameters/versioned/Copter/stable-{v}/apm.pdef.xml"


def _num(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def convert(xml_bytes: bytes) -> dict[str, dict]:
    root = ET.fromstring(xml_bytes)
    out: dict[str, dict] = {}
    for p in root.iter("param"):
        raw = p.get("name", "")
        name = raw.split(":", 1)[1] if ":" in raw else raw
        if not name or name in out:
            # Duplikat (mis. varian heli) → ambil yang pertama (vehicle ArduCopter didahulukan).
            continue
        e: dict = {"d": p.get("humanName", "")}
        if p.get("calibration") == "1":
            e["cal"] = True
        for f in p.findall("field"):
            fname, text = f.get("name"), (f.text or "").strip()
            if fname == "Range":
                parts = text.split()
                if len(parts) == 2 and _num(parts[0]) is not None and _num(parts[1]) is not None:
                    e["r"] = [_num(parts[0]), _num(parts[1])]
            elif fname == "Units":
                e["u"] = text
            elif fname == "RebootRequired" and text.lower() == "true":
                e["reboot"] = True
            elif fname == "ReadOnly" and text.lower() == "true":
                e["ro"] = True
            elif fname == "Calibration" and text == "1":
                e["cal"] = True
            elif fname == "Increment" and _num(text) is not None:
                e["inc"] = _num(text)
            elif fname == "Bitmask":
                bits = {}
                for item in text.split(","):
                    if ":" in item:
                        k, v = item.split(":", 1)
                        bits[k.strip()] = v.strip()
                if bits:
                    e["b"] = bits
        values = p.find("values")
        if values is not None:
            e["v"] = {v.get("code"): (v.text or "").strip() for v in values.findall("value")}
        out[name] = e
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True, help="Versi ArduCopter, mis. 4.6.3")
    ap.add_argument("--xml", help="File apm.pdef.xml lokal (opsional)")
    args = ap.parse_args()

    if args.xml:
        data = Path(args.xml).read_bytes()
    else:
        url = URL.format(v=args.version)
        print(f"Mengunduh {url} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "krti-gcs-param-tool"})
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 (URL tetap)
            data = r.read()

    meta = convert(data)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"ArduCopter-{args.version}.json"
    out.write_text(
        json.dumps({"firmware": f"ArduCopter {args.version}", "params": meta}, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )
    print(f"OK: {len(meta)} parameter -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
