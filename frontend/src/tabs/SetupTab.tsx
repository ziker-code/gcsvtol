import { useEffect, useMemo, useState } from "react";
import { api, fmtParam, post, token } from "../api";
import { useConfirm } from "../components/Confirm";
import { PresetEditor } from "../components/PresetEditor";
import type { DiffResult, DiffRow, Telemetry, UploadReport } from "../types";

interface PresetsInfo {
  profiles: { profile: string; description: string; unit: string; layers: string[] }[];
  layers: { layer: string; kind: string; firmware: string; description: string; params: number; file: string }[];
  errors: string[];
  denylist: string[];
  active_profile: string | null;
}

type Notify = (m: string, k?: "ok" | "err") => void;

/** Tab Setup = Preset Manager (PRD 5): pilih profil → diff → upload → verifikasi → riwayat. */
export function SetupTab({ telem, notify, subscribe }: {
  telem: Telemetry | null; notify: Notify; subscribe: (fn: (ev: any) => void) => () => void;
}) {
  const confirm = useConfirm();
  const [info, setInfo] = useState<PresetsInfo | null>(null);
  const [profile, setProfile] = useState<string>("");
  const [diff, setDiff] = useState<DiffResult | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState("");
  const [job, setJob] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ phase: string; message: string; done?: number; total?: number } | null>(null);
  const [report, setReport] = useState<UploadReport | null>(null);
  const [showSame, setShowSame] = useState(false);
  const connected = telem?.vehicle.link === "connected";
  const armed = !!telem?.vehicle.armed;

  const loadInfo = async (reload = false) => {
    const r = await api<PresetsInfo>(reload ? "/api/presets/reload" : "/api/presets", reload ? { method: "POST" } : {});
    setInfo(r);
    setProfile((p) => p || r.active_profile || r.profiles[0]?.profile || "");
  };
  useEffect(() => { loadInfo().catch((e) => notify(e.message, "err")); }, []); // eslint-disable-line

  // progres upload via WebSocket
  useEffect(() => subscribe((ev) => {
    if (ev.type === "upload_progress" && (!job || ev.job === job)) setProgress(ev);
    if (ev.type === "params_progress") setProgress({ phase: "snapshot", message: "Unduh parameter", done: ev.done, total: ev.total });
  }), [job, subscribe]);

  // polling status job sampai selesai
  useEffect(() => {
    if (!job) return;
    const t = window.setInterval(async () => {
      const r = await api(`/api/presets/upload/${job}`);
      if (r.status !== "running") {
        window.clearInterval(t);
        setJob(null);
        if (r.status === "error") notify(`Upload gagal: ${r.error}`, "err");
        else {
          setReport(r.report);
          notify(`Upload selesai: ${r.report.result.toUpperCase()}`, r.report.result === "hijau" ? "ok" : "err");
          runDiff(false);
        }
      }
    }, 700);
    return () => window.clearInterval(t);
  }, [job]); // eslint-disable-line

  const selectProfile = async (p: string) => {
    setProfile(p);
    setDiff(null);
    try { await post("/api/profile/active", { profile: p }); } catch (e: any) { notify(e.message, "err"); }
  };

  const snapshot = async () => {
    setLoading("Mengunduh parameter…");
    try {
      const r = await api(`/api/params?refresh=true&save=true`);
      notify(`${r.count} parameter diunduh, snapshot ${r.saved}`);
    } catch (e: any) { notify(e.message, "err"); }
    setLoading("");
  };

  const runDiff = async (refresh = true) => {
    if (!profile) return;
    setLoading("Membandingkan dengan preset…");
    try {
      const r = await post<DiffResult>("/api/presets/diff", { profile, refresh, include_same: showSame });
      setDiff(r);
      setSelected(new Set(r.rows.filter((x) => x.action === "change").map((x) => x.name)));
    } catch (e: any) { notify(e.message, "err"); }
    setLoading("");
  };

  const upload = async () => {
    if (!diff) return;
    const rows = diff.rows.filter((r) => r.action === "change" && selected.has(r.name));
    const reboot = rows.filter((r) => r.reboot);
    const ok = await confirm({
      title: `Upload ${rows.length} parameter ke drone?`,
      body: <>
        <p>Profil <b>{profile}</b>. Drone harus tetap DISARMED selama proses.</p>
        {reboot.length > 0 && <p className="warn-text">⚠ {reboot.length} parameter butuh <b>reboot</b> ({reboot.map((r) => r.name).join(", ")}).
          Drone akan di-reboot otomatis lalu parameter diunduh ulang dan diverifikasi.</p>}
        {diff.summary.unknown > 0 && <p className="warn-text">{diff.summary.unknown} parameter tidak dikenal firmware drone akan dilewati
          (bisa muncul setelah reboot).</p>}
      </>,
      confirmLabel: "Upload",
    });
    if (!ok) return;
    try {
      setReport(null);
      const r = await post("/api/presets/upload", { profile, selected: [...selected], allow_reboot: true, token: await token("upload_params") });
      setJob(r.job);
      setProgress({ phase: "start", message: "Memulai upload…" });
    } catch (e: any) { notify(e.message, "err"); }
  };

  const groups = useMemo(() => {
    const g: Record<string, DiffRow[]> = {};
    (diff?.rows ?? []).forEach((r) => { (g[r.category] ??= []).push(r); });
    return g;
  }, [diff]);

  const toggle = (name: string) => setSelected((s) => {
    const n = new Set(s);
    n.has(name) ? n.delete(name) : n.add(name);
    return n;
  });
  const prof = info?.profiles.find((p) => p.profile === profile);

  return (
    <div className="setup">
      <section className="card">
        <h2>1. Pilih profil drone</h2>
        <div className="row wrap">
          <select value={profile} onChange={(e) => selectProfile(e.target.value)}>
            {info?.profiles.map((p) => <option key={p.profile} value={p.profile}>{p.profile} — {p.description}</option>)}
          </select>
          <button onClick={() => loadInfo(true).then(() => notify("Preset dimuat ulang dari disk"))}>Muat ulang preset</button>
        </div>
        {prof && <div className="layers">
          {prof.layers.map((l, i) => {
            const li = info?.layers.find((x) => x.layer === l);
            return <span key={l} className="layer-chip" title={li?.file}>{i + 1}. {l} <small>({li?.kind}, {li?.params} param)</small></span>;
          })}
        </div>}
        {info && info.errors.length > 0 && <div className="issues error">{info.errors.map((e) => <div key={e}>✖ {e}</div>)}</div>}
      </section>

      <section className="card">
        <h2>2. Bandingkan drone dengan preset</h2>
        <div className="row wrap">
          <button disabled={!connected || !!loading} onClick={snapshot}>Unduh parameter (snapshot)</button>
          <button className="primary" disabled={!connected || !!loading || !profile} onClick={() => runDiff(true)}>Bandingkan dengan preset</button>
          <label className="check"><input type="checkbox" checked={showSame} onChange={(e) => setShowSame(e.target.checked)} /> tampilkan yang sama</label>
          {!connected && <span className="muted">Hubungkan drone dulu (bar atas).</span>}
          {loading && <span className="muted">{loading}</span>}
        </div>
        {diff && <>
          <div className="summary">
            <b>{diff.summary.change}</b> berbeda · <b className="red">{diff.summary.unknown}</b> tidak dikenal drone ·{" "}
            <b>{diff.summary.denied}</b> denylist · <b>{diff.summary.reboot}</b> butuh reboot · dari {diff.total_preset_params} parameter preset
            <span className="muted"> · firmware drone {diff.firmware_drone ?? "?"} / metadata {diff.firmware_metadata} · {diff.elapsed_ms} ms</span>
          </div>
          {diff.issues.length > 0 && <div className="issues">
            {diff.issues.map((i, k) => <div key={k} className={i.level}>{i.level === "error" ? "✖" : "⚠"} [{i.layer}] {i.message}</div>)}
          </div>}
          {diff.rows.length === 0 ? <p className="ok-text">✔ Semua parameter drone sudah sama dengan preset.</p> :
            <table className="diff">
              <thead><tr><th></th><th>Parameter</th><th>Drone</th><th></th><th>Preset</th><th>Lapisan</th><th>Status</th><th>Alasan</th></tr></thead>
              {Object.entries(groups).map(([cat, rows]) => (
                <tbody key={cat}>
                  <tr className="cat"><td colSpan={8}>{cat}</td></tr>
                  {rows.map((r) => (
                    <tr key={r.name} className={r.action}>
                      <td>{r.action === "change" && <input type="checkbox" checked={selected.has(r.name)} onChange={() => toggle(r.name)} />}</td>
                      <td className="mono">{r.name}{r.reboot && <span className="tag">reboot</span>}</td>
                      <td className="mono">{fmtParam(r.old)}</td>
                      <td>→</td>
                      <td className="mono"><b>{fmtParam(r.new)}</b></td>
                      <td title={r.overridden.length ? `menimpa ${r.overridden.join(", ")}` : ""}>{r.layer}</td>
                      <td><span className={`status ${r.status}`}>{r.status ?? "-"}</span></td>
                      <td className="alasan">{r.action === "unknown" ? "tidak dikenal firmware drone - dilewati" :
                        r.action === "denied" ? "denylist - tidak pernah diunggah" : r.alasan}{r.log && <span className="muted"> ({r.log})</span>}</td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>}
          <div className="row">
            <button className="primary big" disabled={!connected || armed || !diff.valid || selected.size === 0 || !!job} onClick={upload}>
              Upload {selected.size} parameter
            </button>
            {armed && <span className="red">Drone ARMED - upload diblokir</span>}
            {!diff.valid && <span className="red">Preset tidak valid - perbaiki error di atas</span>}
          </div>
        </>}
        {progress && job && <div className="progress">
          <div>{progress.phase}: {progress.message} {progress.total ? `(${progress.done}/${progress.total})` : ""}</div>
          {progress.total ? <progress value={progress.done} max={progress.total} /> : <progress />}
        </div>}
        {report && <UploadReportView report={report} />}
      </section>

      <SaveToPreset info={info} telem={telem} notify={notify} />
      {prof && <HistoryPanel unit={prof.unit} notify={notify} connected={connected} armed={armed} onJob={setJob} />}
      {info && <PresetEditor layers={prof ? prof.layers.map((l) => info.layers.find((x) => x.layer === l)).filter((x): x is PresetsInfo["layers"][number] => !!x) : info.layers}
        notify={notify} onSaved={() => { loadInfo(true); setDiff(null); }} />}
    </div>
  );
}

function UploadReportView({ report }: { report: UploadReport }) {
  const bad = report.params.filter((p) => !["ok", "same"].includes(p.result));
  return (
    <div className={`report ${report.result}`}>
      <h3>Hasil verifikasi: {report.result.toUpperCase()}</h3>
      <p>{report.message}</p>
      <p className="muted">
        {Object.entries(report.counts).map(([k, v]) => `${k}: ${v}`).join(" · ")} · putaran {report.rounds}
        {report.rebooted ? " · drone di-reboot" : ""} · snapshot: {report.snapshot_before} → {report.snapshot_after}
      </p>
      {bad.length > 0 && <table className="diff">
        <thead><tr><th>Parameter</th><th>Target</th><th>Di drone</th><th>Hasil</th><th>Catatan</th></tr></thead>
        <tbody>{bad.map((p) => <tr key={p.name} className={p.result}>
          <td className="mono">{p.name}</td><td>{fmtParam(p.target)}</td><td>{fmtParam(p.after)}</td><td>{p.result}</td><td>{p.note}</td>
        </tr>)}</tbody>
      </table>}
    </div>
  );
}

function SaveToPreset({ info, telem, notify }: { info: PresetsInfo | null; telem: Telemetry | null; notify: Notify }) {
  const unitLayers = info?.layers.filter((l) => l.kind === "unit") ?? [];
  const [layer, setLayer] = useState("");
  const [names, setNames] = useState("");
  const [status, setStatus] = useState("dites");
  const [alasan, setAlasan] = useState("");
  const [log, setLog] = useState("");
  const [values, setValues] = useState<Record<string, number>>({});

  useEffect(() => { if (!layer && unitLayers[0]) setLayer(unitLayers[0].layer); }, [info]); // eslint-disable-line
  const list = names.split(/[\s,]+/).map((s) => s.trim().toUpperCase()).filter(Boolean);

  const lookup = async () => {
    try {
      const r = await api("/api/params");
      const v: Record<string, number> = {};
      list.forEach((n) => { if (n in r.params) v[n] = r.params[n]; });
      setValues(v);
    } catch (e: any) { notify(e.message, "err"); }
  };
  const save = async () => {
    try {
      const r = await post("/api/presets/save", { layer, items: list.map((name) => ({ name, status, alasan, log: log || null })) });
      notify(`Tersimpan ke ${r.file}: ${r.changed.join(", ")}. ${r.hint}`);
      setNames(""); setAlasan(""); setValues({});
    } catch (e: any) { notify(e.message, "err"); }
  };

  return (
    <section className="card">
      <h2>3. Simpan ke preset (setelah tuning)</h2>
      <p className="muted">Ambil nilai parameter dari drone dan tulis ke lapisan preset (biasanya lapisan Unit) dengan status, alasan, dan ID log riset.
        Status <b>final</b> hanya lewat review Git oleh ketua riset.</p>
      <div className="form-grid">
        <label>Lapisan<select value={layer} onChange={(e) => setLayer(e.target.value)}>
          {info?.layers.map((l) => <option key={l.layer} value={l.layer}>{l.layer} ({l.kind})</option>)}
        </select></label>
        <label>Parameter (pisah koma)<input value={names} onChange={(e) => setNames(e.target.value)} onBlur={lookup} placeholder="ATC_RAT_RLL_P, ATC_RAT_PIT_P" /></label>
        <label>Status<select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="awal">awal</option><option value="dites">dites</option></select></label>
        <label>ID log riset<input value={log} onChange={(e) => setLog(e.target.value)} placeholder="LR-2027-01-12" /></label>
        <label className="wide">Alasan<input value={alasan} onChange={(e) => setAlasan(e.target.value)} placeholder="hasil tuning, terbang stabil di AUW 1 kg" /></label>
      </div>
      {list.length > 0 && <div className="muted">Nilai drone: {list.map((n) => `${n}=${n in values ? fmtParam(values[n]) : "?"}`).join(" · ")}</div>}
      <button disabled={!layer || !list.length || !alasan || (status === "dites" && !log) || !telem?.params_loaded} onClick={save}>Simpan ke preset</button>
    </section>
  );
}

function HistoryPanel({ unit, notify, connected, armed, onJob }: {
  unit: string; notify: Notify; connected: boolean; armed: boolean; onJob: (j: string) => void;
}) {
  const confirm = useConfirm();
  const [entries, setEntries] = useState<{ file: string; size: number; kind: string }[]>([]);
  const load = () => api(`/api/history/${encodeURIComponent(unit)}`).then((r) => setEntries(r.entries)).catch(() => setEntries([]));
  useEffect(() => { load(); }, [unit]); // eslint-disable-line

  const rollback = async (file: string) => {
    const ok = await confirm({
      title: `Rollback ${unit} ke ${file}?`, danger: true, confirmLabel: "Rollback",
      body: <p>Semua parameter (kecuali denylist kalibrasi & read-only) dikembalikan ke snapshot ini, lalu diverifikasi.</p>,
    });
    if (!ok) return;
    try {
      const r = await post(`/api/history/${encodeURIComponent(unit)}/rollback`, { file, token: await token("rollback") });
      onJob(r.job);
    } catch (e: any) { notify(e.message, "err"); }
  };

  return (
    <section className="card">
      <h2>4. Riwayat unit {unit} <button className="small" onClick={load}>↻</button></h2>
      {entries.length === 0 ? <p className="muted">Belum ada snapshot.</p> :
        <table className="history"><tbody>
          {entries.slice(0, 30).map((e) => <tr key={e.file}>
            <td><a href={`/api/history/${encodeURIComponent(unit)}/${encodeURIComponent(e.file)}`} target="_blank">{e.file}</a></td>
            <td className="muted">{(e.size / 1024).toFixed(1)} KB</td>
            <td>{e.kind === "snapshot" && <button className="small" disabled={!connected || armed} onClick={() => rollback(e.file)}>Rollback</button>}</td>
          </tr>)}
        </tbody></table>}
    </section>
  );
}
