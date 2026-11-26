import { useEffect, useState } from "react";
import { api, fmt, post } from "../api";
import type { Telemetry } from "../types";

/** Bar atas: koneksi, heartbeat, armed, mode, baterai, RTK + tombol RTL/LAND (selalu terlihat). */
export function StatusBar({ telem, wsOk, notify }: {
  telem: Telemetry | null; wsOk: boolean; notify: (msg: string, kind?: "ok" | "err") => void;
}) {
  const v = telem?.vehicle;
  const [device, setDevice] = useState(() => localStorage.getItem("krti.device") ?? "auto");
  const [baud, setBaud] = useState(() => localStorage.getItem("krti.baud") ?? "");
  const [ports, setPorts] = useState<{ device: string; description: string; likely_autopilot: boolean }[]>([]);

  useEffect(() => { api("/api/ports").then((r) => setPorts(r.ports)).catch(() => {}); }, []);

  const connect = async () => {
    localStorage.setItem("krti.device", device);
    localStorage.setItem("krti.baud", baud);
    try {
      await post("/api/connect", { device, baud: baud ? Number(baud) : null });
      notify(`Menghubungkan ke ${device}…`);
    } catch (e: any) { notify(e.message, "err"); }
  };
  const act = async (path: string, label: string) => {
    try { await post(path); notify(`${label} dikirim`); } catch (e: any) { notify(e.message, "err"); }
  };

  const linked = v && v.link !== "disconnected";
  const fix = v?.gps.fix_type ?? 0;
  const rtkColor = fix >= 6 ? "green" : fix === 5 ? "yellow" : fix >= 3 ? "yellow" : "red";
  const batt = v?.battery.voltage;
  const minV = telem?.checklist.find((c) => c.id === "battery");

  return (
    <header className="statusbar">
      <div className="brand">KRTI GCS</div>
      <div className="conn">
        <input list="ports" value={linked ? (v?.device ?? device) : device} disabled={!!linked}
          onChange={(e) => setDevice(e.target.value)} title="auto / COM5 / udp:0.0.0.0:14550 / tcp:127.0.0.1:5760" />
        <datalist id="ports">
          <option value="auto">deteksi otomatis</option>
          {ports.map((p) => <option key={p.device} value={p.device}>{p.description}</option>)}
          <option value="udp:0.0.0.0:14550">UDP (ESP32-C3 / SITL)</option>
          <option value="tcp:127.0.0.1:5760">TCP SITL</option>
        </datalist>
        <input className="baud" placeholder="baud" value={baud} onChange={(e) => setBaud(e.target.value)} />
        {linked ? <button onClick={() => act("/api/disconnect", "Putus")}>Putus</button>
          : <button className="primary" onClick={connect}>Hubungkan</button>}
      </div>
      <Pill color={!wsOk ? "red" : v?.link === "connected" ? v.heartbeat : v?.link === "disconnected" ? "gray" : "red"}
        label={!wsOk ? "Backend putus" : v?.link === "connected" ? `HB ${fmt(v.heartbeat_age, 1, "s")}` :
          v?.link === "connecting" ? "Menghubungkan" : v?.link === "lost" ? "Link hilang" : "Tidak terhubung"} />
      {v && v.link !== "disconnected" && <>
        <Pill color={v.armed ? "red" : "green"} label={v.armed ? "ARMED" : "DISARMED"} />
        <Pill color="blue" label={v.mode} />
        <Pill color={minV ? (minV.ok ? "green" : "red") : "gray"} label={`🔋 ${fmt(batt, 2, " V")}`} />
        <Pill color={rtkColor} label={`${v.gps.fix} · ${v.gps.satellites} sat`} />
        <div className="spacer" />
        <button className="big warn" onClick={() => act("/api/action/land", "LAND")}>LAND</button>
        <button className="big danger" onClick={() => act("/api/action/rtl", "RTL")}>RTL</button>
      </>}
    </header>
  );
}

export function Pill({ color, label }: { color: string; label: string }) {
  return <span className={`pill ${color}`}>{label}</span>;
}
