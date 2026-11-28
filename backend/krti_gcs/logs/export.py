"""Ekspor ringkasan penerbangan ke format log riset tim (PRD L-02).

Format log riset tim: masalah / sebab / solusi / evaluasi (PRD 5.6 & 10), dengan ID ``LR-YYYY-MM-DD``.
Bagian itu diisi manusia; aplikasi menyiapkan:
- data penerbangan otomatis dari log sesi (durasi, ketinggian, baterai, RTK, mode, drop),
- "temuan otomatis" sebagai kandidat isi Masalah (tetap harus diperiksa manusia).

Semua fungsi di sini murni (input: daftar entri log JSONL) agar mudah dites.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

FIX_NAMES = {0: "No GPS", 1: "No Fix", 2: "2D", 3: "3D", 4: "DGPS", 5: "RTK Float", 6: "RTK Fixed"}
# Severity MAVLink: 0 EMERGENCY .. 3 ERROR, 4 WARNING
WARN_SEVERITY = 4
DROP_MERGE_S = 3.0  # drop_manual & drop_detected dalam selang ini = drop yang sama
PRE_FLIGHT_S = 5.0  # perintah GCS (arm, mode) sesaat sebelum arm terdeteksi ikut penerbangan itu


def read_entries(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue  # baris terpotong (aplikasi mati mendadak) - lewati
        if isinstance(e, dict) and "t" in e:
            out.append(e)
    return out


@dataclass
class Drop:
    t: float
    source: str  # manual | otomatis
    lat: float | None
    lon: float | None
    alt_rel: float | None
    mode: str | None
    fix: int | None
    wp: int | None = None

    def to_dict(self) -> dict:
        return asdict(self) | {"fix_name": FIX_NAMES.get(self.fix or 0, "?") if self.fix is not None else None}


@dataclass
class Flight:
    no: int
    start: float
    end: float | None = None
    end_logged: bool = True
    samples: list[dict] = field(default_factory=list)
    modes: list[str] = field(default_factory=list)
    drops: list[Drop] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    link_lost: int = 0
    commands: list[str] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return max(0.0, (self.end or self.start) - self.start)

    def stats(self) -> dict:
        def vals(k: str) -> list[float]:
            return [s[k] for s in self.samples if isinstance(s.get(k), (int, float))]
        alt, gs, bv, ba, sats = vals("alt_rel"), vals("gs"), vals("batt_v"), vals("batt_a"), vals("sats")
        fixes = Counter(FIX_NAMES.get(int(s["fix"]), "?") for s in self.samples if s.get("fix") is not None)
        n = sum(fixes.values()) or 1
        return {
            "max_alt_m": max(alt) if alt else None,
            "max_speed_ms": max(gs) if gs else None,
            "batt_start_v": bv[0] if bv else None,
            "batt_end_v": bv[-1] if bv else None,
            "batt_min_v": min(bv) if bv else None,
            "max_current_a": max(ba) if ba else None,
            "min_sats": int(min(sats)) if sats else None,
            "rtk": {k: round(100 * v / n) for k, v in fixes.most_common()},
        }

    def to_dict(self) -> dict:
        return {
            "no": self.no, "start": self.start, "end": self.end, "end_logged": self.end_logged,
            "duration_s": round(self.duration_s, 1), "modes": self.modes,
            "drops": [d.to_dict() for d in self.drops], "messages": self.messages,
            "link_lost": self.link_lost, "commands": self.commands, **self.stats(),
        }


@dataclass
class SessionSummary:
    file: str
    start: float | None
    end: float | None
    version: str | None = None
    devices: list[str] = field(default_factory=list)
    firmware: str | None = None
    profiles: list[str] = field(default_factory=list)
    flights: list[Flight] = field(default_factory=list)
    uploads: list[dict] = field(default_factory=list)
    missions: list[dict] = field(default_factory=list)
    ground_drops: list[Drop] = field(default_factory=list)
    safety: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if k not in ("flights", "ground_drops")}
        d["flights"] = [f.to_dict() for f in self.flights]
        d["ground_drops"] = [g.to_dict() for g in self.ground_drops]
        d["suggested_id"] = suggested_id(self)
        return d


def _clock(t: float | None) -> str:
    return datetime.fromtimestamp(t).strftime("%H:%M:%S") if t else "-"


def _dur(s: float) -> str:
    m, sec = divmod(int(round(s)), 60)
    return f"{m} m {sec:02d} d" if m else f"{sec} d"


def suggested_id(s: SessionSummary) -> str:
    t = s.start or (s.flights[0].start if s.flights else None)
    return "LR-" + (datetime.fromtimestamp(t).strftime("%Y-%m-%d") if t else "YYYY-MM-DD")


def summarize(entries: list[dict], file: str = "", min_battery_v: float | None = None) -> SessionSummary:
    entries = sorted(entries, key=lambda e: e["t"])
    s = SessionSummary(file=file, start=entries[0]["t"] if entries else None,
                       end=entries[-1]["t"] if entries else None)
    cur: Flight | None = None
    pending_manual: list[Drop] = []
    pending_cmds: list[tuple[float, str]] = []

    def add_drop(d: Drop) -> None:
        target = cur.drops if cur else s.ground_drops
        for other in target:
            if abs(other.t - d.t) <= DROP_MERGE_S:
                if d.source == "manual":
                    other.source = "manual"
                return
        target.append(d)

    for e in entries:
        k, t = e.get("kind"), e["t"]
        if k == "app_start":
            s.version = e.get("version")
        elif k == "connect" and e.get("device") and e["device"] not in s.devices:
            s.devices.append(str(e["device"]))
        elif k == "link":
            if e.get("device") and e["device"] not in s.devices:
                s.devices.append(str(e["device"]))
            if e.get("link") == "lost" and cur:
                cur.link_lost += 1
        elif k == "profile_active" and e.get("profile") and e["profile"] not in s.profiles:
            s.profiles.append(e["profile"])
        elif k in ("upload", "rollback"):
            s.uploads.append({"t": t, "kind": k, "profile": e.get("profile"), "result": e.get("result"),
                              "counts": e.get("counts") or {}})
        elif k in ("upload_error", "rollback_error"):
            s.uploads.append({"t": t, "kind": k, "profile": e.get("profile"), "result": "error",
                              "error": e.get("error")})
        elif k == "mission_upload":
            s.missions.append({"t": t, "name": e.get("name"), "items": e.get("items"),
                               "verified": bool(e.get("verified"))})
        elif k == "arm_override":
            s.safety.append(f"{_clock(t)} Arm dengan OVERRIDE checklist (gagal: {', '.join(e.get('failed') or [])})")
        elif k == "emergency_disarm":
            s.safety.append(f"{_clock(t)} DISARM DARURAT di ketinggian {e.get('alt')} m")
        elif k == "flight_start":
            cur = Flight(no=int(e.get("flight") or len(s.flights) + 1), start=t)
            cur.samples.append(e)
            if e.get("mode"):
                cur.modes.append(e["mode"])
            s.flights.append(cur)
            for d in pending_manual:  # drop manual sesaat sebelum event arm tercatat
                if t - d.t <= DROP_MERGE_S:
                    add_drop(d)
            pending_manual.clear()
            cur.commands.extend(f"{_clock(ct)} {label}" for ct, label in pending_cmds if t - ct <= PRE_FLIGHT_S)
            pending_cmds.clear()
        elif k == "telem" and cur:
            cur.samples.append(e)
        elif k == "mode_change":
            if cur and e.get("mode") and (not cur.modes or cur.modes[-1] != e["mode"]):
                cur.modes.append(e["mode"])
        elif k == "flight_end":
            if cur:
                cur.samples.append(e)
                cur.end = t
            cur = None
        elif k == "drop_detected":
            d = Drop(t, "otomatis", e.get("lat"), e.get("lon"), e.get("alt_rel"), e.get("mode"), e.get("fix"),
                     e.get("wp"))
            if e.get("armed") and cur:
                add_drop(d)
            elif not e.get("armed"):
                target = s.ground_drops
                if not any(abs(o.t - d.t) <= DROP_MERGE_S for o in target):
                    target.append(d)
        elif k == "drop_manual":
            d = Drop(t, "manual", e.get("lat"), e.get("lon"), e.get("alt_rel"), e.get("mode"), None)
            if cur:
                add_drop(d)
            else:
                pending_manual.append(d)
        elif k in ("takeoff", "auto", "rtl", "land", "mode", "arm", "disarm"):
            label = {"takeoff": f"takeoff {e.get('alt')} m", "auto": f"AUTO ({e.get('mission')})",
                     "mode": f"mode {e.get('mode')}",
                     "arm": "ARM" + (" (override)" if e.get("override") else "")}.get(k, k.upper())
            if cur:
                cur.commands.append(f"{_clock(t)} {label}")
            else:
                pending_cmds.append((t, label))
        elif k == "statustext":
            sev = e.get("severity")
            if isinstance(sev, int) and sev <= WARN_SEVERITY:
                msg = f"{_clock(t)} {e.get('text')}"
                (cur.messages if cur else s.messages).append(msg)

    if cur and cur.end is None:  # aplikasi ditutup / link hilang sebelum disarm tercatat
        cur.end = cur.samples[-1]["t"] if cur.samples else cur.start
        cur.end_logged = False

    # perbaiki RTK pada drop manual dari sampel terdekat
    for f in s.flights:
        for d in f.drops:
            if d.fix is None and f.samples:
                near = min(f.samples, key=lambda x: abs(x["t"] - d.t))
                d.fix = near.get("fix")

    s.findings = auto_findings(s, min_battery_v)
    return s


def auto_findings(s: SessionSummary, min_battery_v: float | None = None) -> list[str]:
    out: list[str] = []
    for f in s.flights:
        st = f.stats()
        tag = f"Penerbangan {f.no}"
        if not f.end_logged:
            out.append(f"{tag}: disarm tidak tercatat (link hilang / GCS ditutup saat masih armed)")
        if f.link_lost:
            out.append(f"{tag}: link telemetri hilang {f.link_lost}x")
        if min_battery_v and st["batt_min_v"] is not None and st["batt_min_v"] < min_battery_v:
            out.append(f"{tag}: baterai turun ke {st['batt_min_v']:.2f} V (< ambang {min_battery_v:g} V)")
        for d in f.drops:
            if d.fix is not None and d.fix < 6:
                out.append(f"{tag}: drop {_clock(d.t)} tanpa RTK Fixed ({FIX_NAMES.get(d.fix, '?')})")
        if "AUTO" in f.modes and not f.drops:
            out.append(f"{tag}: misi AUTO tanpa drop terdeteksi")
        for m in f.messages:
            out.append(f"{tag}: pesan drone - {m}")
    out.extend(s.safety)
    for u in s.uploads:
        if u.get("result") not in ("hijau",):
            out.append(f"{_clock(u['t'])} {u['kind']} preset {u.get('profile')}: {str(u.get('result')).upper()}"
                       + (f" ({u.get('error')})" if u.get("error") else ""))
    for m in s.missions:
        if not m["verified"]:
            out.append(f"{_clock(m['t'])} misi '{m['name']}' tidak terverifikasi setelah upload")
    return out


@dataclass
class ResearchForm:
    lr_id: str = ""
    judul: str = ""
    penulis: str = ""
    masalah: str = ""
    sebab: str = ""
    solusi: str = ""
    evaluasi: str = ""


def _fmt(v, digits: int = 1, unit: str = "") -> str:
    if v is None:
        return "-"
    return f"{v:.{digits}f}{unit}"


def _section(title: str, body: str, hint: str) -> list[str]:
    return [f"## {title}", "", body.strip() if body.strip() else f"_{hint}_", ""]


def to_markdown(s: SessionSummary, form: ResearchForm, unit: str | None = None) -> str:
    lr = form.lr_id.strip() or suggested_id(s)
    judul = form.judul.strip() or "Penerbangan uji"
    day = datetime.fromtimestamp(s.start).strftime("%d %B %Y") if s.start else "-"
    lines = [f"# {lr} — {judul}", ""]
    lines += ["| | |", "|---|---|",
              f"| Tanggal | {day} ({_clock(s.start)}–{_clock(s.end)}) |",
              f"| Penulis | {form.penulis.strip() or '-'} |",
              f"| Unit / profil | {unit or ', '.join(s.profiles) or '-'} |",
              f"| Koneksi | {', '.join(s.devices) or '-'} |",
              f"| Penerbangan | {len(s.flights)} (total {_dur(sum(f.duration_s for f in s.flights))}) |",
              f"| Log sesi GCS | `{s.file}` (KRTI GCS {s.version or '?'}) |", ""]

    masalah = form.masalah
    if not masalah.strip() and s.findings:
        masalah = "Temuan otomatis dari log (periksa & lengkapi):\n\n" + "\n".join(f"- {x}" for x in s.findings)
    lines += _section("Masalah", masalah, "Apa yang tidak sesuai harapan? (isi)")
    lines += _section("Sebab", form.sebab, "Dugaan/penyebab yang sudah dicek (isi)")
    lines += _section("Solusi", form.solusi, "Perubahan yang dilakukan: parameter, hardware, prosedur (isi)")
    lines += _section("Evaluasi", form.evaluasi, "Hasil setelah solusi diterapkan & langkah berikutnya (isi)")

    lines += ["---", "", "## Lampiran: data otomatis dari log sesi GCS", ""]
    if not s.flights:
        lines += ["_Tidak ada penerbangan (arm → disarm) di sesi ini._", ""]
    for f in s.flights:
        st = f.stats()
        rtk = ", ".join(f"{k} {v}%" for k, v in st["rtk"].items()) or "-"
        lines += [f"### Penerbangan {f.no} — {_clock(f.start)}–{_clock(f.end)} ({_dur(f.duration_s)})"
                  + ("" if f.end_logged else " ⚠ disarm tidak tercatat"), "",
                  "| Data | Nilai |", "|---|---|",
                  f"| Ketinggian maks | {_fmt(st['max_alt_m'], 1, ' m')} |",
                  f"| Kecepatan maks | {_fmt(st['max_speed_ms'], 1, ' m/s')} |",
                  f"| Baterai awal → akhir (min) | {_fmt(st['batt_start_v'], 2, ' V')} → {_fmt(st['batt_end_v'], 2, ' V')}"
                  f" ({_fmt(st['batt_min_v'], 2, ' V')}) |",
                  f"| Arus maks | {_fmt(st['max_current_a'], 1, ' A')} |",
                  f"| GPS / RTK | {rtk}; satelit min {st['min_sats'] if st['min_sats'] is not None else '-'} |",
                  f"| Urutan mode | {' → '.join(f.modes) or '-'} |",
                  f"| Link hilang | {f.link_lost}x |", ""]
        if f.drops:
            lines += ["| Drop | Waktu | Sumber | Posisi | Ketinggian | Mode | GPS |", "|---|---|---|---|---|---|---|"]
            for i, d in enumerate(f.drops, 1):
                pos = f"{d.lat:.7f}, {d.lon:.7f}" if d.lat is not None and d.lon is not None else "-"
                lines.append(f"| {i} | {_clock(d.t)} | {d.source} | {pos} | {_fmt(d.alt_rel, 1, ' m')} | {d.mode or '-'} "
                             f"| {FIX_NAMES.get(d.fix, '-') if d.fix is not None else '-'} |")
            lines.append("")
        if f.commands:
            lines += ["Perintah GCS: " + "; ".join(f.commands), ""]
        if f.messages:
            lines += ["Pesan peringatan drone:", ""] + [f"- {m}" for m in f.messages] + [""]

    act = []
    for u in s.uploads:
        c = u.get("counts") or {}
        cnt = ", ".join(f"{k} {v}" for k, v in c.items())
        act.append(f"- {_clock(u['t'])} {u['kind']} preset `{u.get('profile')}` → **{str(u.get('result')).upper()}**"
                   + (f" ({cnt})" if cnt else "") + (f" — {u.get('error')}" if u.get("error") else ""))
    for m in s.missions:
        act.append(f"- {_clock(m['t'])} upload misi `{m['name']}` ({m['items']} item) → "
                   + ("terverifikasi" if m["verified"] else "**TIDAK terverifikasi**"))
    for d in s.ground_drops:
        act.append(f"- {_clock(d.t)} uji servo drop di darat")
    act += [f"- {x}" for x in s.safety]
    if act:
        lines += ["### Aktivitas GCS", ""] + act + [""]
    if s.messages:
        lines += ["### Pesan peringatan di luar penerbangan", ""] + [f"- {m}" for m in s.messages[:30]] + [""]
    lines += ["_Dibuat otomatis oleh KRTI GCS (L-02). Data mentah: log sesi JSONL di folder `logs/sessions/`._", ""]
    return "\n".join(lines)
