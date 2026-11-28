import { useEffect, useMemo, useState } from "react";
import { api, fmtParam, put } from "../api";
import { useConfirm } from "./Confirm";

type Notify = (m: string, k?: "ok" | "err") => void;
type Status = "awal" | "dites" | "final";

interface Meta { display: string; units: string; range: [number, number] | null; reboot: boolean; values: Record<string, string> | null }
interface LayerParam { name: string; value: number; status: Status; alasan: string; log: string | null; reboot: boolean | null; drone: number | null; meta: Meta | null }
interface Issue { level: "error" | "warning"; code: string; message: string; param?: string | null }
interface LayerData {
  layer: string; kind: string; firmware: string; description: string; file: string; hash: string; raw: string;
  params: LayerParam[]; issues: Issue[]; used_by: string[]; metadata_firmware: string; denylist: string[];
}
interface Row { name: string; value: string; status: Status; alasan: string; log: string; isNew?: boolean; deleted?: boolean; orig?: LayerParam }

const toRow = (p: LayerParam): Row => ({ name: p.name, value: fmtParam(p.value), status: p.status, alasan: p.alasan, log: p.log ?? "", orig: p });

function rowChanged(r: Row): boolean {
  if (r.isNew || r.deleted || !r.orig) return true;
  const o = r.orig;
  return Number(r.value) !== o.value || r.status !== o.status || r.alasan.trim() !== o.alasan || (r.log.trim() || null) !== (o.log || null);
}

function rowProblem(r: Row, denylist: string[]): string | null {
  if (r.deleted) return null;
  if (!/^[A-Z0-9_]{1,16}$/.test(r.name)) return "nama parameter: huruf kapital/angka/_ maks 16";
  if (denylist.some((p) => new RegExp("^" + p.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".") + "$").test(r.name)))
    return "ada di denylist (kalibrasi) - tidak boleh masuk preset";
  if (r.value.trim() === "" || !Number.isFinite(Number(r.value))) return "nilai harus angka";
  const rg = r.orig?.meta?.range;
  if (rg && (Number(r.value) < rg[0] || Number(r.value) > rg[1])) return `di luar rentang [${rg[0]}, ${rg[1]}]`;
  if (!r.alasan.trim()) return "alasan wajib";
  if (r.status === "dites" && !r.log.trim()) return "status dites wajib ID log riset";
  return null;
}

/** Editor preset di UI (PRD P-10). Aturan sama dengan validator CI; backend tetap memeriksa ulang. */
export function PresetEditor({ layers, notify, onSaved }: {
  layers: { layer: string; kind: string; params: number }[]; notify: Notify; onSaved: () => void;
}) {
  const confirm = useConfirm();
  const [name, setName] = useState("");
  const [data, setData] = useState<LayerData | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [mode, setMode] = useState<"form" | "yaml">("form");
  const [raw, setRaw] = useState("");
  const [filter, setFilter] = useState("");
  const [saving, setSaving] = useState(false);
  const [serverIssues, setServerIssues] = useState<Issue[]>([]);

  const load = async (n = name) => {
    if (!n) return;
    try {
      const d = await api<LayerData>(`/api/presets/layer/${encodeURIComponent(n)}`);
      setData(d); setRows(d.params.map(toRow)); setRaw(d.raw); setServerIssues([]);
    } catch (e: any) { notify(e.message, "err"); }
  };
  useEffect(() => { if (!name && layers.length) setName(layers[layers.length - 1].layer); }, [layers]); // eslint-disable-line
  useEffect(() => { load(name); }, [name]); // eslint-disable-line

  const changed = rows.filter(rowChanged);
  const problems = useMemo(() => {
    const m: Record<string, string> = {};
    const seen = new Set<string>();
    rows.forEach((r, i) => {
      const p = rowProblem(r, data?.denylist ?? []) ?? (seen.has(r.name) && !r.deleted ? "nama ganda" : null);
      if (!r.deleted) seen.add(r.name);
      if (p && rowChanged(r)) m[i] = p;
    });
    return m;
  }, [rows, data]);
  const dirty = mode === "form" ? changed.length > 0 : raw !== data?.raw;

  const set = (i: number, patch: Partial<Row>) => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const addRow = () => setRows((rs) => [...rs, { name: "", value: "", status: "awal", alasan: "", log: "", isNew: true }]);

  const switchMode = async (m: "form" | "yaml") => {
    if (dirty && !(await confirm({ title: "Buang perubahan yang belum disimpan?", confirmLabel: "Buang", danger: true }))) return;
    setMode(m); load();
  };

  const conflict = async (e: any) => {
    if (e.status === 409) {
      notify("File berubah di tempat lain (Git pull / editor lain). Data dimuat ulang - ulangi perubahanmu.", "err");
      await load();
    } else {
      notify(e.message, "err");
      const issues = (e.detail && e.detail.issues) || [];
      setServerIssues(issues);
    }
  };

  const save = async () => {
    if (!data) return;
    const upserts = changed.filter((r) => !r.deleted).map((r) => ({
      name: r.name, value: Number(r.value), status: r.status, alasan: r.alasan.trim(), log: r.log.trim() || null,
    }));
    const deletes = changed.filter((r) => r.deleted && !r.isNew).map((r) => r.name);
    const ok = await confirm({
      title: `Simpan ${upserts.length + deletes.length} perubahan ke ${data.file}?`,
      body: <>
        {upserts.length > 0 && <p>Ubah/tambah: <span className="mono">{upserts.map((u) => `${u.name}=${u.value}`).join(", ")}</span></p>}
        {deletes.length > 0 && <p className="warn-text">Hapus: <span className="mono">{deletes.join(", ")}</span></p>}
        <p className="muted">Dipakai profil: {data.used_by.join(", ") || "-"}. File di disk berubah; setelah ini commit ke Git agar bisa direview.</p>
      </>,
      confirmLabel: "Simpan",
    });
    if (!ok) return;
    setSaving(true);
    try {
      const r = await put(`/api/presets/layer/${encodeURIComponent(data.layer)}`, { hash: data.hash, upserts, deletes });
      notify(`Tersimpan (${[...r.changed, ...r.deleted.map((d: string) => `-${d}`)].join(", ") || "tidak ada perubahan"}). ${r.hint}`);
      await load(); onSaved();
    } catch (e: any) { await conflict(e); }
    setSaving(false);
  };

  const saveRaw = async () => {
    if (!data) return;
    if (!(await confirm({ title: `Simpan YAML ${data.file}?`, body: <p>Isi file diganti teks ini setelah lolos validasi.</p>, confirmLabel: "Simpan" }))) return;
    setSaving(true);
    try {
      const r = await put(`/api/presets/layer/${encodeURIComponent(data.layer)}/raw`, { hash: data.hash, text: raw });
      notify(`YAML tersimpan (berubah: ${r.changed.join(", ") || "-"}${r.deleted.length ? `, dihapus: ${r.deleted.join(", ")}` : ""}). ${r.hint}`);
      await load(); onSaved();
    } catch (e: any) { await conflict(e); }
    setSaving(false);
  };

  const q = filter.trim().toUpperCase();
  const issues = [...(data?.issues ?? []), ...serverIssues];

  return (
    <section className="card">
      <h2>5. Editor preset</h2>
      <p className="muted">Edit parameter satu lapisan tanpa membuka file YAML. Aturan sama dengan validator CI: denylist ditolak, nilai dicek
        terhadap rentang ArduPilot, <b>dites</b> wajib ID log riset, dan parameter <b>final</b> terkunci (ubah hanya lewat review Git).
        Perubahan langsung ditulis ke file - jangan lupa commit.</p>
      <div className="row wrap">
        <select value={name} onChange={(e) => setName(e.target.value)}>
          {layers.map((l) => <option key={l.layer} value={l.layer}>{l.layer} ({l.kind}, {l.params} param)</option>)}
        </select>
        <button className={mode === "form" ? "primary" : ""} onClick={() => switchMode("form")}>Tabel</button>
        <button className={mode === "yaml" ? "primary" : ""} onClick={() => switchMode("yaml")}>YAML (Lanjutan)</button>
        <button onClick={() => load()} disabled={saving}>Muat ulang</button>
        {data && <span className="muted small">{data.file} · dipakai {data.used_by.join(", ") || "-"} · metadata {data.metadata_firmware}</span>}
      </div>
      {issues.length > 0 && <div className="issues">
        {issues.map((i, k) => <div key={k} className={i.level}>{i.level === "error" ? "✖" : "⚠"} {i.message}</div>)}
      </div>}

      {data && mode === "form" && <>
        <div className="row"><input placeholder="cari parameter…" value={filter} onChange={(e) => setFilter(e.target.value)} /></div>
        <div className="editor-scroll">
          <table className="editor">
            <thead><tr><th>Parameter</th><th>Nilai</th><th>Status</th><th>Alasan</th><th>ID log</th><th>Drone</th><th></th></tr></thead>
            <tbody>
              {rows.map((r, i) => {
                if (q && !r.name.includes(q) && !r.isNew) return null;
                const locked = r.orig?.status === "final";
                const m = r.orig?.meta;
                return (
                  <tr key={i} className={`${r.deleted ? "deleted" : ""} ${rowChanged(r) ? "changed" : ""} ${problems[i] ? "bad" : ""}`}>
                    <td>
                      {r.isNew ? <input className="mono pname" value={r.name} placeholder="NAMA_PARAM"
                        onChange={(e) => set(i, { name: e.target.value.toUpperCase().trim() })} />
                        : <span className="mono" title={m?.display}>{r.name}</span>}
                      {m && <div className="muted small">{m.display}{m.units ? ` · ${m.units}` : ""}{m.range ? ` · [${m.range[0]}, ${m.range[1]}]` : ""}{m.reboot ? " · reboot" : ""}</div>}
                      {r.orig && !m && <div className="warning small">tidak dikenal metadata</div>}
                      {problems[i] && <div className="error small">✖ {problems[i]}</div>}
                    </td>
                    <td>{m?.values && Object.keys(m.values).length <= 40 && Object.keys(m.values).every((k) => /^-?\d+$/.test(k))
                      ? <select disabled={locked || r.deleted} value={r.value} onChange={(e) => set(i, { value: e.target.value })}>
                          {!(r.value in m.values) && <option value={r.value}>{r.value}</option>}
                          {Object.entries(m.values).map(([k, v]) => <option key={k} value={k}>{k}: {v}</option>)}
                        </select>
                      : <input className="num mono" disabled={locked || r.deleted} value={r.value} onChange={(e) => set(i, { value: e.target.value })} />}</td>
                    <td>{locked ? <span className="status final" title="ubah hanya lewat review Git">final 🔒</span>
                      : <select disabled={r.deleted} value={r.status} onChange={(e) => set(i, { status: e.target.value as Status })}>
                          <option value="awal">awal</option><option value="dites">dites</option>
                        </select>}</td>
                    <td><input className="alasan-input" disabled={locked || r.deleted} value={r.alasan} onChange={(e) => set(i, { alasan: e.target.value })} /></td>
                    <td><input className="log-input" disabled={locked || r.deleted} value={r.log} placeholder={r.status === "dites" ? "LR-…" : ""}
                      onChange={(e) => set(i, { log: e.target.value })} /></td>
                    <td className="mono muted">{r.orig?.drone != null ? fmtParam(r.orig.drone) : "-"}</td>
                    <td className="nowrap">
                      {!locked && <button className="small" onClick={() => r.isNew ? setRows((rs) => rs.filter((_, k) => k !== i)) : set(i, { deleted: !r.deleted })}>
                        {r.deleted ? "batal hapus" : "hapus"}</button>}
                      {r.orig && rowChanged(r) && !r.deleted && <button className="small" onClick={() => set(i, toRow(r.orig!))}>↺</button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="row">
          <button onClick={addRow}>+ Tambah parameter</button>
          <span className="spacer" />
          <span className="muted">{changed.length} perubahan</span>
          <button className="primary" disabled={!changed.length || Object.keys(problems).length > 0 || saving} onClick={save}>Simpan ke file</button>
        </div>
      </>}

      {data && mode === "yaml" && <>
        <textarea className="yaml" spellCheck={false} value={raw} onChange={(e) => setRaw(e.target.value)} />
        <div className="row">
          <span className="muted small">Untuk blok <span className="mono">gcs:</span> (drop, batas misi, ambang baterai) dan komentar. Nama lapisan & kind tidak bisa diubah di sini.</span>
          <span className="spacer" />
          <button disabled={raw === data.raw || saving} onClick={() => setRaw(data.raw)}>Batalkan</button>
          <button className="primary" disabled={raw === data.raw || saving} onClick={saveRaw}>Simpan YAML</button>
        </div>
      </>}
    </section>
  );
}
