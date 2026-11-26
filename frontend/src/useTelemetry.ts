import { useEffect, useRef, useState } from "react";
import type { Telemetry } from "./types";

type Listener = (ev: any) => void;

/** Sambungan WebSocket ke /ws/telemetry dengan reconnect otomatis. */
export function useTelemetry() {
  const [telem, setTelem] = useState<Telemetry | null>(null);
  const [wsOk, setWsOk] = useState(false);
  const listeners = useRef(new Set<Listener>());

  useEffect(() => {
    let ws: WebSocket | null = null;
    let stop = false;
    let timer: number | undefined;
    const open = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws/telemetry`);
      ws.onopen = () => setWsOk(true);
      ws.onclose = () => {
        setWsOk(false);
        if (!stop) timer = window.setTimeout(open, 1500);
      };
      ws.onmessage = (m) => {
        const ev = JSON.parse(m.data);
        if (ev.type === "telemetry") setTelem(ev);
        else listeners.current.forEach((fn) => fn(ev));
      };
    };
    open();
    return () => { stop = true; window.clearTimeout(timer); ws?.close(); };
  }, []);

  const subscribe = (fn: Listener) => {
    listeners.current.add(fn);
    return () => { listeners.current.delete(fn); };
  };
  return { telem, wsOk, subscribe };
}
