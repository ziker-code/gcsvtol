import { useEffect, useState } from "react";
import { api, post } from "../api";

type Notify = (m: string, k?: "ok" | "err") => void;

interface FlightSum {
  no: number; start: number; duration_s: number; end_logged: boolean; modes: string[]; drops: unknown[];
  max_alt_m: number | null; batt_min_v: number | null;
}
interface Summary {
  file: string; current: boolean; suggested_id: string; unit: string | null; flights: FlightSum[]; findings: string[];
}

const EMPTY = { lr_id: "", judul: "", penulis: "", masalah: "", sebab: "", solusi: "", evaluasi: "" };
const clock = (t: number) => new Date(t * 1000).toLocaleTimeString("id-ID", { hour12: false });

/** Ekspor ringkasan penerbangan ke format log riset tim (PRD L-02): masalah / sebab / solusi / evaluasi. */
export function ResearchLog({ notify }: { notify: Notify }) {
  const [open, setOpen] = useState(false);
  const [files, setFiles] = useState<string[]>([]);
  const [file, setFile] = useState("");
  const [sum, setSum] = useState<Summary | null>(null);
  const [form, setForm] = useState(() => ({ ...EMPTY, penulis: localStorage.getItem("krti.penulis") ?? "" }));
  const [md, setMd] = useState("");

  const loadFiles = () => api<{ files: string[] }>("/api/logs/files").then((r) => {
    setFiles(r.files);
    setFile((f) => f || r.files[0] || "");
  }).catch((e) => notify(e.message, "err"));
  useEffect(() => { if (open) loadFiles(); }, [open]); // eslint-disable-line
  useEffect(() => {
    if (!open || !file) return;
    setMd("");
    api<Summary>(`/api/logs/summary?file=${encodeURIComponent(file)}`).then(setSum).catch((e) => notify(e.message, "err"));
  }, [file, open]); // eslint-disable-line

  const field = (k: keyof typeof EMPTY, label: string, area = false, ph = "") => (
    <label className={area ? "wide" : ""}>{label}
      {area ? <textarea rows={2} value={form[k]} placeholder={ph} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
        : <input value={form[k]} placeholder={ph} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />}
    </label>
  );

  const build = async () => {
    try {
      localStorage.setItem("krti.penulis", form.penulis);
      const r = await post<{ markdown: string; filename: string }>("/api/logs/export", { file, ...form });
      setMd(r.markdown);
      return r;
    } catch (e: any) { notify(e.message, "err"); }
  };
  const download = async () => {
    const r = await build();
    if (!r) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([r.markdown], { type: "text/markdown;charset=utf-8" }));
    a.download = r.filename;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const copy = async () => {
    const r = await build();
    if (!r) return;
    try { await navigator.clipboard.writeText(r.markdown); notify("Entri log riset disalin"); }
    catch { notify("Tidak bisa menyalin otomatis - salin dari pratinjau", "err"); }
  };

  return (
    <section className="card">
      <h3>Log riset <button className="small" onClick={() => setOpen(!open)}>{open ? "tutup" : "buka"}</button></h3>
      {!open ? <p className="muted small">Ekspor ringkasan penerbangan sesi ini ke format log riset (masalah / sebab / solusi / evaluasi).</p> : <>
        <div className="row wrap">
          <select value={file} onChange={(e) => setFile(e.target.value)}>
            {files.map((f) => <option key={f} value={f}>{f}{sum?.current && f === sum.file ? " (sesi ini)" : ""}</option>)}
          </select>
          <button className="small" onClick={() => { loadFiles(); if (file) api<Summary>(`/api/logs/summary?file=${encodeURIComponent(file)}`).then(setSum); }}>↻</button>
        </div>
        {sum && <>
          <p className="small">{sum.flights.length === 0 ? "Belum ada penerbangan (arm → disarm) di sesi ini." :
            sum.flights.map((f) => `#${f.no} ${clock(f.start)} ${Math.round(f.duration_s)} s, maks ${f.max_alt_m ?? "-"} m, ${f.drops.length} drop, `
              + `baterai min ${f.batt_min_v ?? "-"} V${f.end_logged ? "" : " ⚠"}`).join(" · ")}</p>
          {sum.findings.length > 0 && <div className="issues">
            <div className="muted small">Temuan otomatis (masuk ke "Masalah" jika dikosongkan):</div>
            {sum.findings.map((x, i) => <div key={i} className="warning small">⚠ {x}</div>)}
          </div>}
          <div className="form-grid log-form">
            {field("lr_id", "ID log", false, sum.suggested_id)}
            {field("penulis", "Penulis")}
            {field("judul", "Judul", false, "Uji drop misi KRTI")}
            {field("masalah", "Masalah", true, "kosongkan = pakai temuan otomatis")}
            {field("sebab", "Sebab", true)}
            {field("solusi", "Solusi", true)}
            {field("evaluasi", "Evaluasi", true)}
          </div>
          <div className="row wrap">
            <button className="primary" onClick={download}>Unduh .md</button>
            <button onClick={copy}>Salin</button>
            <button onClick={build}>Pratinjau</button>
            <button className="small" onClick={() => setForm({ ...EMPTY, penulis: form.penulis })}>Kosongkan</button>
          </div>
          {md && <pre className="md-preview">{md}</pre>}
        </>}
      </>}
    </section>
  );
}
