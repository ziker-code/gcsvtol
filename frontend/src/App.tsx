import { useCallback, useEffect, useState } from "react";
import { ConfirmProvider } from "./components/Confirm";
import { StatusBar } from "./components/StatusBar";
import { FlyTab } from "./tabs/FlyTab";
import { MissionTab } from "./tabs/MissionTab";
import { SetupTab } from "./tabs/SetupTab";
import type { Mission } from "./types";
import { useTelemetry } from "./useTelemetry";

type Tab = "setup" | "misi" | "terbang";
interface Toast { id: number; msg: string; kind: "ok" | "err" }

const EMPTY: Mission = { name: "misi-krti", items: [], note: "" };

export default function App() {
  const { telem, wsOk, subscribe } = useTelemetry();
  const [tab, setTab] = useState<Tab>(() => (localStorage.getItem("krti.tab") as Tab) || "setup");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [mission, setMission] = useState<Mission>(() => {
    try { return JSON.parse(localStorage.getItem("krti.mission") || "") as Mission; } catch { return EMPTY; }
  });

  useEffect(() => { localStorage.setItem("krti.tab", tab); }, [tab]);
  useEffect(() => { localStorage.setItem("krti.mission", JSON.stringify(mission)); }, [mission]);

  const notify = useCallback((msg: string, kind: "ok" | "err" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, msg, kind }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "err" ? 8000 : 4000);
  }, []);

  return (
    <ConfirmProvider>
      <StatusBar telem={telem} wsOk={wsOk} notify={notify} />
      <nav className="tabs">
        {([["setup", "Setup (Preset)"], ["misi", "Misi"], ["terbang", "Terbang"]] as [Tab, string][]).map(([k, l]) => (
          <button key={k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
        <span className="spacer" />
        <span className="muted small">
          {telem?.vehicle.firmware ?? ""} {telem?.active_profile ? `· profil ${telem.active_profile}` : ""} · {telem?.params_loaded ?? 0} parameter
        </span>
      </nav>
      <main>
        {tab === "setup" && <SetupTab telem={telem} notify={notify} subscribe={subscribe} />}
        {tab === "misi" && <MissionTab telem={telem} notify={notify} mission={mission} setMission={setMission} />}
        {tab === "terbang" && <FlyTab telem={telem} notify={notify} mission={mission} subscribe={subscribe} />}
      </main>
      <div className="toasts">{toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.msg}</div>)}</div>
    </ConfirmProvider>
  );
}
