import { useEffect, useState } from "react";
import { api, post } from "../api";
import { MapView } from "../components/MapView";
import type { ItemKind, Mission, MissionItem, Telemetry } from "../types";

type Notify = (m: string, k?: "ok" | "err") => void;
interface Limits { min_alt_m: number; max_alt_m: number; default_alt_m: number; default_speed_ms: number; fence_radius_m: number | null }
interface Validation { ok: boolean; issues: { level: string; index: number | null; message: string }[]; items: any[] }

const KIND_LABEL: Record<ItemKind, string> = { takeoff: "Takeoff", waypoint: "Waypoint", drop: "Drop P3K", land: "Land", rtl: "RTL" };

/** Tab Misi (PRD 6.5): klik peta → waypoint, template KRTI, validasi, upload + verifikasi, simpan/muat. */
export function MissionTab({ telem, notify, mission, setMission }: {
  telem: Telemetry | null; notify: Notify; mission: Mission; setMission: (m: Mission) => void;
}) {
  const [limits, setLimits] = useState<Limits | null>(null);
  const [drop, setDrop] = useState<any>(null);
  const [clickMode, setClickMode] = useState<"waypoint" | "drop" | "none">("waypoint");
  const [val, setVal] = useState<Validation | null>(null);
  const [files, setFiles] = useState<string[]>([]);
  const [target, setTarget] = useState({ lat: "", lon: "" });
  const [busy, setBusy] = useState(false);
  const connected = telem?.vehicle.link === "connected";

  useEffect(() => {
    api("/api/mission/config").then((r) => { setLimits(r.limits); setDrop(r.drop); }).catch(() => {});
    api("/api/mission/files").then((r) => setFiles(r.missions)).catch(() => {});
  }, [telem?.active_profile]);

  const items = mission.items;
  const setItems = (its: MissionItem[]) => { setMission({ ...mission, items: its }); setVal(null); };
  const update = (i: number, patch: Partial<MissionItem>) => setItems(items.map((it, k) => (k === i ? { ...it, ...patch } : it)));
  const alt = limits?.default_alt_m ?? 10;
  const speed = limits?.default_speed_ms ?? 3;

  const onMapClick = (lat: number, lon: number) => {
    if (clickMode === "none") return;
    const its = [...items];
    // sisipkan sebelum Land/RTL terakhir bila ada
    const endIdx = its.length && ["land", "rtl"].includes(its[its.length - 1].kind) ? its.length - 1 : its.length;
    const n = its.filter((i) => i.kind === "waypoint").length + 1;
    its.splice(endIdx, 0, { kind: clickMode, lat, lon, alt, speed, hold_s: 0, label: clickMode === "drop" ? "Drop P3K" : `WP${n}` });
    if (!its.length || its[0].kind !== "takeoff") its.unshift({ kind: "takeoff", lat: null, lon: null, alt, speed: null, hold_s: 0, label: "Takeoff" });
    setItems(its);
    if (clickMode === "drop") setClickMode("waypoint");
  };

  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= items.length) return;
    const its = [...items];
    [its[i], its[j]] = [its[j], its[i]];
    setItems(its);
  };

  const template = async () => {
    const lat = parseFloat(target.lat), lon = parseFloat(target.lon);
    if (Number.isNaN(lat) || Number.isNaN(lon)) return notify("Isi koordinat target drop dari panitia", "err");
    const wps = items.filter((i) => i.kind === "waypoint" && i.lat != null).map((i) => [i.lat, i.lon]);
    try {
      const m = await post<Mission>("/api/mission/template", { waypoints_before: wps, target: [lat, lon], waypoints_after: [], end: "rtl" });
      setMission({ ...m, name: mission.name || m.name });
      setVal(null);
      notify("Template KRTI dibuat: Takeoff → WP → Drop → RTL");
    } catch (e: any) { notify(e.message, "err"); }
  };

  const validate = async () => {
    try { setVal(await post<Validation>("/api/mission/validate", mission)); } catch (e: any) { notify(e.message, "err"); }
  };
  const upload = async () => {
    setBusy(true);
    try {
      const r = await post("/api/mission/upload", mission);
      notify(r.verified ? `Misi terunggah & terverifikasi (${r.items} item)` : `Misi terunggah tapi BEDA: ${r.diffs.join("; ")}`, r.verified ? "ok" : "err");
    } catch (e: any) { notify(e.message, "err"); }
    setBusy(false);
  };
  const download = async () => {
    try {
      const r = await api("/api/mission");
      notify(`Misi di drone: ${r.items.length} item${r.matches_plan === true ? " (cocok dengan rencana)" : r.matches_plan === false ? " (BEDA dengan rencana)" : ""}`);
      setVal({ ok: true, issues: [], items: r.items });
    } catch (e: any) { notify(e.message, "err"); }
  };
  const saveFile = async () => {
    try { const r = await post("/api/mission/files", mission); notify(`Disimpan: missions/${r.file}`); setFiles((f) => [...new Set([...f, r.file.replace(/\.json$/, "")])]); }
    catch (e: any) { notify(e.message, "err"); }
  };
  const loadFile = async (name: string) => {
    try { setMission(await api(`/api/mission/files/${encodeURIComponent(name)}`)); setVal(null); } catch (e: any) { notify(e.message, "err"); }
  };
  const exportWp = async () => {
    const res = await fetch("/api/mission/export.waypoints", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(mission) });
    if (!res.ok) return notify(await res.text(), "err");
    const blob = new Blob([await res.text()], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${mission.name || "misi"}.waypoints`;
    a.click();
  };

  return (
    <div className="split">
      <div className="map-pane">
        <div className="map-toolbar">
          Klik peta untuk menambah:
          <button className={clickMode === "waypoint" ? "primary small" : "small"} onClick={() => setClickMode("waypoint")}>Waypoint</button>
          <button className={clickMode === "drop" ? "primary small" : "small"} onClick={() => setClickMode("drop")}>Titik drop</button>
          <button className={clickMode === "none" ? "primary small" : "small"} onClick={() => setClickMode("none")}>Kunci</button>
          <span className="muted">Marker bisa digeser.</span>
        </div>
        <MapView vehicle={telem?.vehicle} items={items} onClick={onMapClick}
          onMoveItem={(i, lat, lon) => update(i, { lat, lon })} />
      </div>
      <div className="side">
        <section className="card">
          <div className="row wrap">
            <input value={mission.name} onChange={(e) => setMission({ ...mission, name: e.target.value })} placeholder="nama misi" />
            <button onClick={saveFile}>Simpan file</button>
            <select value="" onChange={(e) => e.target.value && loadFile(e.target.value)}>
              <option value="">Muat file…</option>
              {files.map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
            <button onClick={exportWp} title="Format Mission Planner (cadangan)">Ekspor .waypoints</button>
            <button className="danger small" onClick={() => setItems([])}>Kosongkan</button>
          </div>
        </section>
        <section className="card">
          <h3>Template KRTI</h3>
          <p className="muted">Takeoff → waypoint yang sudah diklik → Drop di target → RTL. Koordinat target dari data panitia.</p>
          <div className="row wrap">
            <input placeholder="lat target" value={target.lat} onChange={(e) => setTarget({ ...target, lat: e.target.value })} />
            <input placeholder="lon target" value={target.lon} onChange={(e) => setTarget({ ...target, lon: e.target.value })} />
            <button onClick={template}>Buat template</button>
          </div>
          {drop ? <p className="muted">Drop: {drop.method} di SERVO{drop.servo_channel}, buka {drop.pwm_open} / tutup {drop.pwm_close} PWM, hover {drop.hover_before_s}s, tahan {drop.hold_open_s}s (dari preset Misi)</p>
            : <p className="red">Profil aktif tidak punya konfigurasi drop (lapisan Misi).</p>}
        </section>
        <section className="card">
          <h3>Item misi ({items.length})</h3>
          {limits && <p className="muted">Batas: ketinggian {limits.min_alt_m}-{limits.max_alt_m} m{limits.fence_radius_m ? `, geofence ${limits.fence_radius_m} m dari home` : ""}</p>}
          <table className="items">
            <thead><tr><th>#</th><th>Jenis</th><th>Alt (m)</th><th>Kec. (m/s)</th><th>Tahan (s)</th><th></th></tr></thead>
            <tbody>{items.map((it, i) => {
              const iss = val?.issues.filter((x) => x.index === i) ?? [];
              return (
                <tr key={i} className={iss.some((x) => x.level === "error") ? "unknown" : ""} title={iss.map((x) => x.message).join("\n")}>
                  <td>{i + 1}</td>
                  <td><select value={it.kind} onChange={(e) => update(i, { kind: e.target.value as ItemKind })}>
                    {Object.entries(KIND_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
                    {it.lat != null && <div className="muted mono small">{it.lat.toFixed(6)}, {it.lon!.toFixed(6)}</div>}</td>
                  <td><input type="number" className="num" value={it.alt} onChange={(e) => update(i, { alt: Number(e.target.value) })} /></td>
                  <td><input type="number" className="num" value={it.speed ?? ""} onChange={(e) => update(i, { speed: e.target.value ? Number(e.target.value) : null })} /></td>
                  <td><input type="number" className="num" value={it.hold_s} onChange={(e) => update(i, { hold_s: Number(e.target.value) })} /></td>
                  <td className="nowrap">
                    <button className="small" onClick={() => move(i, -1)}>↑</button>
                    <button className="small" onClick={() => move(i, 1)}>↓</button>
                    <button className="small danger" onClick={() => setItems(items.filter((_, k) => k !== i))}>✕</button>
                  </td>
                </tr>
              );
            })}</tbody>
          </table>
          <div className="row wrap">
            <button onClick={() => setItems([...items, { kind: "rtl", lat: null, lon: null, alt: 0, speed: null, hold_s: 0, label: "RTL" }])}>+ RTL</button>
            <button onClick={() => setItems([...items, { kind: "land", lat: null, lon: null, alt: 0, speed: null, hold_s: 0, label: "Land" }])}>+ Land</button>
            <button onClick={validate}>Validasi</button>
            <button className="primary" disabled={!connected || busy || !items.length} onClick={upload}>{busy ? "Mengunggah…" : "Upload ke drone"}</button>
            <button disabled={!connected} onClick={download}>Unduh dari drone</button>
          </div>
          {telem && <p className={telem.mission.verified ? "ok-text" : "muted"}>
            Status drone: {telem.mission.uploaded_count}/{telem.mission.planned_count} item {telem.mission.verified ? "✔ terverifikasi" : "(belum terverifikasi)"}</p>}
        </section>
        {val && <section className="card">
          <h3>{val.ok ? "✔ Validasi lulus" : "✖ Validasi gagal"}</h3>
          {val.issues.map((x, k) => <div key={k} className={x.level}>{x.level === "error" ? "✖" : "⚠"} {x.index != null ? `#${x.index + 1}: ` : ""}{x.message}</div>)}
          {val.items.length > 0 && <details><summary>{val.items.length} item MAVLink</summary>
            <table className="items small"><tbody>{val.items.map((r: any) => <tr key={r.seq}>
              <td>{r.seq}</td><td className="mono">{r.command}</td><td>{r.note}</td><td className="mono">p1={r.param1} p2={r.param2}</td><td>{r.z} m</td>
            </tr>)}</tbody></table></details>}
        </section>}
      </div>
    </div>
  );
}
