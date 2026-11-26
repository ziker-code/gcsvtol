import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

/** Dialog konfirmasi berbasis Promise. `double: true` = konfirmasi ganda (ketik kata kunci). */
export interface ConfirmOpts {
  title: string;
  body?: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  double?: string; // kata yang harus diketik pengguna untuk konfirmasi kedua
}

type ConfirmFn = (o: ConfirmOpts) => Promise<boolean>;
const Ctx = createContext<ConfirmFn>(async () => false);
export const useConfirm = () => useContext(Ctx);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [opts, setOpts] = useState<ConfirmOpts | null>(null);
  const [typed, setTyped] = useState("");
  const resolver = useRef<(v: boolean) => void>();

  const confirm = useCallback<ConfirmFn>((o) => {
    setOpts(o);
    setTyped("");
    return new Promise<boolean>((res) => { resolver.current = res; });
  }, []);

  const close = (v: boolean) => {
    resolver.current?.(v);
    setOpts(null);
  };
  const blocked = !!opts?.double && typed.trim().toUpperCase() !== opts.double.toUpperCase();

  return (
    <Ctx.Provider value={confirm}>
      {children}
      {opts && (
        <div className="modal-backdrop" onClick={() => close(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>{opts.title}</h3>
            {opts.body && <div className="modal-body">{opts.body}</div>}
            {opts.double && (
              <label className="double">
                Konfirmasi kedua: ketik <b>{opts.double}</b>
                <input autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} />
              </label>
            )}
            <div className="row end">
              <button onClick={() => close(false)}>Batal</button>
              <button className={opts.danger ? "danger" : "primary"} disabled={blocked} onClick={() => close(true)}>
                {opts.confirmLabel ?? "Ya, lanjutkan"}
              </button>
            </div>
          </div>
        </div>
      )}
    </Ctx.Provider>
  );
}
