// Tipe data dari backend (lihat backend/krti_gcs/api/context.py::snapshot).

export interface Vehicle {
  link: "disconnected" | "connecting" | "connected" | "lost";
  device: string | null;
  heartbeat_age: number | null;
  heartbeat: "green" | "yellow" | "red";
  firmware: string | null;
  sysid: number;
  armed: boolean;
  mode: string;
  prearm_ok: boolean | null;
  attitude: { roll: number; pitch: number; yaw: number };
  position: {
    lat: number | null; lon: number | null; alt_rel: number; alt_msl: number;
    heading: number; groundspeed: number; climb: number;
  };
  throttle: number;
  battery: { voltage: number | null; current: number | null; remaining: number | null };
  gps: { fix_type: number; fix: string; satellites: number; hdop: number | null };
  home: { lat: number | null; lon: number | null; alt: number | null };
  mission_seq: number;
  servo: Record<string, number>;
  trail: [number, number][];
}

export interface RtkStatus {
  running: boolean;
  port: string | null;
  error: string | null;
  bytes_total: number;
  frames_total: number;
  frames_sent: number;
  throughput_bps: number;
  correction_age_s: number | null;
  types: Record<string, number>;
  survey: { duration_s: number; accuracy_m: number; observations: number; valid: boolean; active: boolean } | null;
  saved_base?: { lat: number; lon: number; alt: number; accuracy_m: number; saved: string } | null;
}

export interface CheckItem { id: string; label: string; ok: boolean; detail: string }

export interface Telemetry {
  type: "telemetry";
  vehicle: Vehicle;
  rtk: RtkStatus;
  checklist: CheckItem[];
  mission: { planned_count: number; uploaded_count: number; verified: boolean; name: string };
  drop: { tested: boolean; last_pwm: number | null };
  active_profile: string | null;
  no_rtk_mode: boolean;
  params_loaded: number;
  busy: boolean;
}

export interface DiffRow {
  name: string; category: string; action: "change" | "unknown" | "denied" | "same";
  old: number | null; new: number; layer: string; status: string | null; alasan: string;
  log: string | null; reboot: boolean; overridden: string[];
}

export interface Issue { level: "error" | "warning"; code: string; message: string; layer?: string; param?: string }

export interface DiffResult {
  profile: string; unit: string; layers: string[]; firmware_drone: string | null; firmware_metadata: string;
  valid: boolean; issues: Issue[]; summary: Record<string, number>; rows: DiffRow[];
  groups: Record<string, DiffRow[]>; total_preset_params: number; elapsed_ms: number;
}

export interface ParamResult {
  name: string; target: number; before: number | null; after: number | null; result: string;
  attempts: number; layer: string; reboot: boolean; note: string;
}

export interface UploadReport {
  profile: string; unit: string; result: "hijau" | "kuning" | "merah" | "terputus" | "pending";
  message: string; rounds: number; rebooted: boolean; reboot_pending: boolean;
  snapshot_before: string | null; snapshot_after: string | null; report_file: string | null;
  params: ParamResult[]; counts: Record<string, number>; firmware: string | null;
}

export type ItemKind = "takeoff" | "waypoint" | "drop" | "land" | "rtl";

export interface MissionItem {
  kind: ItemKind; lat: number | null; lon: number | null; alt: number; speed: number | null;
  hold_s: number; label: string;
}

export interface Mission { name: string; items: MissionItem[]; note: string }

export interface LogEntry { t: number; time: string; kind: string; [k: string]: unknown }
