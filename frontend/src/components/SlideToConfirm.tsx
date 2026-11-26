import { useRef, useState } from "react";

/** Geser sampai ujung untuk konfirmasi (PRD 6.6 - drop manual tidak boleh terpicu tak sengaja). */
export function SlideToConfirm({ label, onConfirm, disabled }: {
  label: string; onConfirm: () => void; disabled?: boolean;
}) {
  const track = useRef<HTMLDivElement>(null);
  const [x, setX] = useState(0);
  const [drag, setDrag] = useState(false);
  const KNOB = 44;

  const max = () => (track.current ? track.current.clientWidth - KNOB : 1);
  const move = (clientX: number) => {
    if (!track.current) return;
    const r = track.current.getBoundingClientRect();
    setX(Math.max(0, Math.min(max(), clientX - r.left - KNOB / 2)));
  };
  const end = () => {
    setDrag(false);
    if (x >= max() * 0.95) onConfirm();
    setX(0);
  };

  return (
    <div
      ref={track}
      className={`slide ${disabled ? "disabled" : ""}`}
      onPointerMove={(e) => drag && move(e.clientX)}
      onPointerUp={end}
      onPointerLeave={() => drag && end()}
    >
      <span className="slide-label">{label}</span>
      <div
        className="slide-knob"
        style={{ transform: `translateX(${x}px)` }}
        onPointerDown={(e) => {
          if (disabled) return;
          (e.target as HTMLElement).setPointerCapture(e.pointerId);
          setDrag(true);
        }}
      >
        ➜
      </div>
    </div>
  );
}
