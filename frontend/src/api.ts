// Helper pemanggilan REST backend. Semua error dilempar sebagai Error dengan pesan dari backend.

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const res = await fetch(path, {
    method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
    headers: opts.body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  let data: any = text;
  try { data = text ? JSON.parse(text) : null; } catch { /* teks biasa */ }
  if (!res.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? data.detail : text;
    const msg = typeof detail === "string" ? detail
      : detail && typeof detail === "object" && "message" in detail ? String(detail.message) : JSON.stringify(detail);
    const err = new Error(msg) as Error & { status?: number; detail?: unknown };
    err.status = res.status;
    err.detail = detail;
    throw err;
  }
  return data as T;
}

export const post = <T = any>(path: string, body: unknown = {}) => api<T>(path, { body });
export const put = <T = any>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });

/** Minta token konfirmasi untuk aksi berbahaya (dipanggil SETELAH pengguna mengonfirmasi). */
export async function token(action: string): Promise<string> {
  const r = await post<{ token: string }>("/api/action/token", { action });
  return r.token;
}

export function fmt(v: number | null | undefined, digits = 1, unit = ""): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  return `${v.toFixed(digits)}${unit}`;
}

export function fmtParam(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6)));
}
