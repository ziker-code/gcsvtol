import { useEffect, useState } from "react";
import { api, fmt, post, token } from "../api";
import { useConfirm } from "../components/Confirm";
import { MapView } from "../components/MapView";
import { ResearchLog } from "../components/ResearchLog";
import { SlideToConfirm } from "../components/SlideToConfirm";
import type { LogEntry, Mission, Telemetry } from "../types";

type Notify = (m: string, k?: "ok" | "err") => void;
const MODES = ["STABILIZE", "ALT_HOLD", "LOITER", "GUIDED", "AUTO", "BRAKE"];

/** Tab Terbang (PRD 6.1, 6.3, 6.4, 6.7): peta besar + checklist + RTK + aksi dengan pengaman. */
export function FlyTab({ telem, notify, mission, subscribe }: {
  telem: Telemetry | null; notify: Notify; mission: Mission; subscribe: (fn: (ev: any) => void) => () => void;
}) {
  const confirm = useConfirm();
  const v = telem?.vehicle;
  const connected = v?.link === "connected";
  const armed = !!v?.armed;
  const allOk = !!telem?.checklist.length && telem.checklist.every((c) => c.ok);
  const [follow, setFollow] = useState(true);
  const [takeoffAlt, setTakeoffAlt] = useState(5);
  const [mode, setMode] = useState("LOITER");
  const [messages, setMessages] = useState<{ t: number; severity?: number; text: string }[]>([]);

  useEffect(() => subscribe((ev) => {
    if (ev.type === "statustext") setMessages((m) => [{ t: ev.t, severity: ev.severity, text: ev.text }, ...m].slice(0, 80));
    if (ev.type === "log") {
      const e = ev.entry as LogEntry;
      if (!["statustext"].includes(e.kind)) setMessages((m) => [{ t: e.t, text: `[GCS] ${e.kind}` }, ...m].slice(0, 80));
    }
  }), [subscribe]);

  const run = async (label: string, fn: () => Promise<any>) => {
    try { await fn(); notify(`${label} berhasil`); } catch (e: any) { notify(`${label}: ${e.message}`, "err"); }
  };

  const arm = async () => {
    if (!allOk) {
      const failed = telem!.checklist.filter((c) => !c.ok).map((c) => c.label);
      const ok = await confirm({
        title: "Checklist belum hijau — override ARM?", danger: true, double: "ARM",
        body: <><p>Item yang belum lulus:</p><ul>{failed.map((f) => <li key={f}>{f}</li>)}</ul><p>Override dicatat di log sesi.</p></>,
        confirmLabel: "Override & ARM",
      });
      if (!ok) return;
      return run("ARM (override)", async () => post("/api/action/arm", { token: await token("arm"), override: true, override_token: await token("arm_override") }));
    }
    if (!(await confirm({ title: "ARM motor?", body: <p>Pastikan area aman dan pilot RC siap mengambil alih.</p>, confirmLabel: "ARM", danger: true }))) return;
    run("ARM", async () => post("/api/action/arm", { token: await token("arm") }));
  };

  const disarm = async () => {
    if (!(await confirm({ title: "DISARM?", body: <p>Diblokir backend bila drone sedang terbang.</p>, confirmLabel: "DISARM" }))) return;
    run("DISARM", async () => post("/api/action/disarm", { token: await token("disarm") }));
  };

  const emergency = async () => {
    const ok = await confirm({
      title: "DISARM DARURAT", danger: true, double: "MATIKAN",
      body: <p className="red">Motor langsung mati walau drone di udara — drone AKAN JATUH. Hanya untuk keadaan darurat.</p>,
      confirmLabel: "Matikan motor sekarang",
    });
    if (!ok) return;
    run("Disarm darurat", async () => post("/api/action/disarm", { token: await token("emergency_disarm"), emergency: true, token2: await token("emergency_disarm_2") }));
  };

  const takeoff = async () => {
    if (!(await confirm({ title: `Takeoff ke ${takeoffAlt} m (GUIDED)?`, confirmLabel: "Takeoff", danger: true }))) return;
    run("Takeoff", async () => post("/api/action/takeoff", { alt: takeoffAlt, token: await token("takeoff") }));
  };

  const auto = async () => {
    const m = telem!.mission;
    const ok = await confirm({
      title: "Mulai misi AUTO?", danger: true, confirmLabel: "Mulai AUTO",
      body: <>
        <p>Misi <b>{m.name || mission.name}</b>: {m.uploaded_count} item di drone {m.verified ? "✔ terverifikasi" : "✖ BELUM terverifikasi"}.</p>
        <ul>{mission.items.map((i, k) => <li key={k}>{i.label || i.kind} — {i.alt} m</li>)}</ul>
      </>,
    });
    if (!ok) return;
    run("AUTO", async () => post("/api/action/auto", { token: await token("auto") }));
  };

  const changeMode = async () => {
    if (!(await confirm({ title: `Ganti mode ke ${mode}?`, confirmLabel: "Ganti mode" }))) return;
    run(`Mode ${mode}`, async () => post("/api/action/mode", { mode, token: await token("mode") }));
  };

  const servoTest = (position: "open" | "close") =>
    run(`Uji servo ${position === "open" ? "buka" : "tutup"}`, async () => post("/api/action/servo-test", { position, token: await token("servo_test") }));

  const dropNow = () => run("DROP", async () => post("/api/action/drop", { token: await token("drop") }));

  return (
    <div className="split fly">
      <div className="map-pane">
        <div className="map-toolbar">
          <label className="check"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> ikuti drone</label>
          {v && <span className="hud">
            Alt <b>{fmt(v.position.alt_rel, 1, " m")}</b> · GS <b>{fmt(v.position.groundspeed, 1, " m/s")}</b> ·
            Climb {fmt(v.position.climb, 1)} · Hdg {fmt(v.position.heading, 0, "°")} · Roll {fmt(v.attitude.roll, 0, "°")} ·
            Pitch {fmt(v.attitude.pitch, 0, "°")} · Thr {v.throttle}% · WP {v.mission_seq}
          </span>}
        </div>
        <MapView vehicle={v} items={mission.items} follow={follow} />
      </div>
      <div className="side">
        <section className="card">
          <h3>Checklist pra-terbang {allOk ? <span className="ok-text">✔ siap</span> : <span className="red">✖</span>}</h3>
          <ul className="checklist">
            {telem?.checklist.map((c) => <li key={c.id} className={c.ok ? "ok" : "bad"}>
              <span>{c.ok ? "✔" : "✖"}</span><div><b>{c.label}</b><div className="muted">{c.detail}</div></div></li>)}
          </ul>
          <label className="check"><input type="checkbox" checked={!!telem?.no_rtk_mode}
            onChange={(e) => post("/api/checklist/mode", { no_rtk: e.target.checked })} /> Mode tanpa RTK (cukup GPS 3D)</label>
        </section>

        <section className="card actions">
          <h3>Aksi</h3>
          <div className="row wrap">
            {!armed ? <button className={allOk ? "primary big" : "big"} disabled={!connected} onClick={arm}>ARM{allOk ? "" : " (checklist ✖)"}</button>
              : <button className="big" onClick={disarm}>DISARM</button>}
            <input type="number" className="num" value={takeoffAlt} min={1} max={40} onChange={(e) => setTakeoffAlt(Number(e.target.value))} />
            <button disabled={!connected || !armed} onClick={takeoff}>Takeoff</button>
            <button className="primary" disabled={!connected || !telem?.mission.verified} onClick={auto}>Mulai AUTO</button>
          </div>
          <div className="row wrap">
            <select value={mode} onChange={(e) => setMode(e.target.value)}>{MODES.map((m) => <option key={m}>{m}</option>)}</select>
            <button disabled={!connected} onClick={changeMode}>Ganti mode</button>
          </div>
          <h4>Drop P3K</h4>
          <SlideToConfirm label="Geser untuk DROP" disabled={!connected} onConfirm={dropNow} />
          <div className="row wrap">
            <span className="muted">Uji servo (hanya disarmed):</span>
            <button className="small" disabled={!connected || armed} onClick={() => servoTest("open")}>Buka</button>
            <button className="small" disabled={!connected || armed} onClick={() => servoTest("close")}>Tutup</button>
            <span className="muted">{telem?.drop.tested ? "✔ sudah diuji" : "belum diuji"} · PWM {telem?.drop.last_pwm ?? "-"}</span>
          </div>
          <button className="danger small emergency" disabled={!connected || !armed} onClick={emergency}>Disarm darurat…</button>
        </section>

        <RtkPanel telem={telem} notify={notify} />
        <ResearchLog notify={notify} />

        <section className="card">
          <h3>Pesan</h3>
          <div className="messages">
            {messages.map((m, i) => <div key={i} className={m.severity !== undefined && m.severity <= 3 ? "red" : ""}>
              <span className="muted">{new Date(m.t * 1000).toLocaleTimeString()}</span> {m.text}</div>)}
          </div>
        </section>
      </div>
    </div>
  );
}

function RtkPanel({ telem, notify }: { telem: Telemetry | null; notify: Notify }) {
  const r = telem?.rtk;
  const g = telem?.vehicle.gps;
  const [port, setPort] = useState(() => localStorage.getItem("krti.rtkport") ?? "");
  const [dur, setDur] = useState(120);
  const [acc, setAcc] = useState(2.0);
  const [saved, setSaved] = useState<any>(null);
  useEffect(() => { api("/api/rtk/status").then((s) => setSaved(s.saved_base)).catch(() => {}); }, [r?.running]);

  const call = async (label: string, path: string, body: any = {}) => {
    try { const res = await post(path, body); notify(`${label} OK`); return res; } catch (e: any) { notify(`${label}: ${e.message}`, "err"); }
  };
  const age = r?.correction_age_s ?? null;
  const fixClass = (g?.fix_type ?? 0) >= 6 ? "ok-text" : (g?.fix_type ?? 0) === 5 ? "warn-text" : (g?.fix_type ?? 0) >= 3 ? "warn-text" : "red";

  return (
    <section className="card">
      <h3>RTK</h3>
      <table className="kv"><tbody>
        <tr><td>Status fix</td><td className={fixClass}><b>{g?.fix ?? "-"}</b></td></tr>
        <tr><td>Satelit</td><td className={(g?.satellites ?? 0) < 10 ? "red" : ""}>{g?.satellites ?? "-"}</td></tr>
        <tr><td>HDOP</td><td className={(g?.hdop ?? 99) > 1.0 ? "warn-text" : ""}>{fmt(g?.hdop, 2)}</td></tr>
        <tr><td>Umur koreksi</td><td className={age === null || age > 5 ? "red" : ""}>{age === null ? "-" : `${age.toFixed(1)} s`}</td></tr>
        <tr><td>Throughput</td><td className={r?.running && !r.throughput_bps ? "red" : ""}>{fmt(r?.throughput_bps, 0, " B/s")}</td></tr>
        {r?.survey && <tr><td>Survey-in</td><td>{r.survey.active ? "berjalan" : r.survey.valid ? "✔ valid" : "belum"} · {r.survey.duration_s}s ·
          akurasi {r.survey.accuracy_m.toFixed(2)} m (target {acc} m)</td></tr>}
        {r && Object.keys(r.types).length > 0 && <tr><td>Pesan RTCM</td><td className="mono small">{Object.entries(r.types).map(([k, n]) => `${k}:${n}`).join(" ")}</td></tr>}
      </tbody></table>
      {r?.error && <p className="red">{r.error}</p>}
      <div className="row wrap">
        <input placeholder="port base (COM7)" value={port} onChange={(e) => { setPort(e.target.value); localStorage.setItem("krti.rtkport", e.target.value); }} />
        {r?.running ? <button onClick={() => call("Stop relay", "/api/rtk/stop")}>Stop relay</button>
          : <button className="primary" disabled={!port} onClick={() => call("Relay RTK", "/api/rtk/start", { port })}>Mulai relay</button>}
      </div>
      <div className="row wrap">
        <label>durasi (s)<input type="number" className="num" value={dur} onChange={(e) => setDur(Number(e.target.value))} /></label>
        <label>akurasi (m)<input type="number" className="num" step="0.1" value={acc} onChange={(e) => setAcc(Number(e.target.value))} /></label>
        <button disabled={!r?.running} onClick={() => call("Survey-in", "/api/rtk/survey", { duration_s: dur, accuracy_m: acc })}>Survey-in</button>
        <button disabled={!r?.survey?.valid} onClick={() => call("Simpan posisi base", "/api/rtk/save-base").then(setSaved)}>Simpan posisi base</button>
        <button disabled={!r?.running || !saved} onClick={() => call("Pakai posisi tersimpan", "/api/rtk/use-base")}>Pakai posisi tersimpan</button>
      </div>
      {saved && <p className="muted">Base tersimpan: {saved.lat?.toFixed(7)}, {saved.lon?.toFixed(7)} ({saved.saved})</p>}
    </section>
  );
}
