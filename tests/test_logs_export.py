"""Tes perekam penerbangan & ekspor log riset (L-02)."""
from __future__ import annotations

from krti_gcs.connection.state import VehicleState
from krti_gcs.logs.export import ResearchForm, read_entries, summarize, to_markdown
from krti_gcs.logs.flight import FlightRecorder
from krti_gcs.logs.session import SessionLog
from krti_gcs.presets.models import DropConfig

DROP = DropConfig(method="servo", servo_channel=9, pwm_open=1900, pwm_close=1100)


class Rec:
    def __init__(self):
        self.entries: list[dict] = []
        self.t = 1_800_000_000.0

    def write(self, kind, **data):
        e = {"t": self.t, "kind": kind, **data}
        self.entries.append(e)
        return e


def fly(rec: Rec, r: FlightRecorder, s: VehicleState, seconds: float, **changes):
    for k, v in changes.items():
        setattr(s, k, v)
    end = rec.t + seconds
    while rec.t < end:
        r.tick(s, DROP, now=rec.t)
        rec.t += 0.25


def scripted_session() -> list[dict]:
    rec = Rec()
    r = FlightRecorder(rec.write, telem_every_s=2.0)
    s = VehicleState(link="connected", mode="STABILIZE", lat=-6.55, lon=106.72, battery_v=16.6, fix_type=6,
                     satellites=18)
    s.servo[9] = 1100
    rec.write("app_start", version="0.1.0")
    rec.write("profile_active", profile="VTOL-01")
    fly(rec, r, s, 2)
    s.servo[9] = 1900                      # uji servo di darat
    fly(rec, r, s, 1)
    s.servo[9] = 1100
    fly(rec, r, s, 1)
    rec.write("mission_upload", name="krti", items=12, verified=True)
    fly(rec, r, s, 1, armed=True, mode="GUIDED")       # arm (mis. dari RC)
    fly(rec, r, s, 5, alt_rel=8.0, groundspeed=2.5, battery_v=15.9, battery_a=22.0, mode="AUTO")
    s.servo[9] = 1900                      # drop otomatis dari misi, RTK Float
    fly(rec, r, s, 2, fix_type=5)
    s.servo[9] = 1100
    rec.write("statustext", severity=4, text="Vibration compensation ON")
    fly(rec, r, s, 4, battery_v=14.9, fix_type=6, mode="RTL", alt_rel=3.0)
    fly(rec, r, s, 1, armed=False, alt_rel=0.0, mode="LAND")
    rec.write("upload", profile="VTOL-01", result="kuning", counts={"ok": 30, "failed": 1})
    return rec.entries


def test_recorder_events():
    e = scripted_session()
    kinds = [x["kind"] for x in e]
    assert kinds.count("flight_start") == 1 and kinds.count("flight_end") == 1
    drops = [x for x in e if x["kind"] == "drop_detected"]
    assert len(drops) == 2 and drops[0]["armed"] is False and drops[1]["armed"] is True
    assert drops[1]["mode"] == "AUTO" and drops[1]["fix"] == 5
    assert kinds.count("telem") >= 4
    assert any(x["kind"] == "mode_change" and x["mode"] == "AUTO" for x in e)


def test_recorder_ignores_disconnected():
    rec = Rec()
    r = FlightRecorder(rec.write)
    r.tick(VehicleState(link="lost", armed=True), DROP, now=1)
    assert rec.entries == []


def test_summary_and_findings():
    s = summarize(scripted_session(), "x.jsonl", min_battery_v=15.2)
    assert len(s.flights) == 1
    f = s.flights[0]
    st = f.stats()
    assert st["max_alt_m"] == 8.0 and st["batt_min_v"] == 14.9 and st["max_current_a"] == 22.0
    assert f.modes[:2] == ["GUIDED", "AUTO"] and "RTL" in f.modes
    assert len(f.drops) == 1 and f.drops[0].source == "otomatis"
    assert len(s.ground_drops) == 1
    text = "\n".join(s.findings)
    assert "14.90 V" in text and "tanpa RTK Fixed" in text and "Vibration" in text and "KUNING" in text


def test_manual_drop_merged_with_detected():
    entries = scripted_session()
    det = [x for x in entries if x["kind"] == "drop_detected" and x["armed"]][0]
    entries.append({"t": det["t"] - 0.5, "kind": "drop_manual", "lat": 1, "lon": 2, "alt_rel": 8, "mode": "AUTO"})
    f = summarize(entries).flights[0]
    assert len(f.drops) == 1 and f.drops[0].source == "manual"


def test_unfinished_flight_flagged():
    entries = [x for x in scripted_session() if x["kind"] != "flight_end"]
    s = summarize(entries)
    assert not s.flights[0].end_logged and any("disarm tidak tercatat" in x for x in s.findings)


def test_markdown_format():
    s = summarize(scripted_session(), "20270112-090000.jsonl", 15.2)
    md = to_markdown(s, ResearchForm(judul="Uji drop", penulis="Tim", sebab="angin"), "VTOL-01")
    assert md.startswith("# LR-")
    for h in ("## Masalah", "## Sebab", "## Solusi", "## Evaluasi", "### Penerbangan 1"):
        assert h in md
    assert "Temuan otomatis" in md and "angin" in md and "_Perubahan yang dilakukan" in md
    md2 = to_markdown(s, ResearchForm(lr_id="LR-2027-01-12", masalah="servo macet"))
    assert md2.startswith("# LR-2027-01-12") and "Temuan otomatis" not in md2


def test_read_entries_skips_broken_line(tmp_path):
    log = SessionLog(tmp_path)
    log.write("app_start", version="1")
    with log.path.open("a", encoding="utf-8") as f:
        f.write('{"t": 1, "kind": "terpot')
    assert [e["kind"] for e in read_entries(log.path)] == ["app_start"]


def test_empty_session_markdown():
    md = to_markdown(summarize([]), ResearchForm())
    assert "Tidak ada penerbangan" in md and "LR-YYYY-MM-DD" in md


def test_commands_just_before_arm_belong_to_flight():
    entries = scripted_session()
    start = [x for x in entries if x["kind"] == "flight_start"][0]["t"]
    entries += [{"t": start - 1.0, "kind": "arm", "override": True},
                {"t": start - 0.5, "kind": "mode", "mode": "GUIDED"},
                {"t": start - 60, "kind": "mode", "mode": "LOITER"}]
    cmds = " ".join(summarize(entries).flights[0].commands)
    assert "ARM (override)" in cmds and "mode GUIDED" in cmds and "LOITER" not in cmds
