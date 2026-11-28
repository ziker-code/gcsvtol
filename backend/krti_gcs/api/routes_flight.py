"""Endpoint koneksi, aksi penerbangan, checklist, RTK, dan log (tab Terbang)."""
from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..connection.ports import list_serial_ports
from ..logs.export import ResearchForm, read_entries, summarize, to_markdown
from ..safety.checklist import all_ok
from .context import AppContext
from .deps import api_errors, ctx, require_connected

router = APIRouter(prefix="/api", tags=["terbang"])


# ---------------------------------------------------------------- koneksi (K-01, K-02)
@router.get("/ports")
def ports():
    return {"ports": list_serial_ports(),
            "examples": ["auto", "COM5", "/dev/ttyACM0", "udp:0.0.0.0:14550", "tcp:127.0.0.1:5760"]}


class ConnectBody(BaseModel):
    device: str = "auto"
    baud: int | None = None


@router.post("/connect")
def connect(body: ConnectBody, c: AppContext = Depends(ctx)):
    c.conn.connect(body.device.strip(), body.baud)
    c.event("connect", device=body.device, baud=body.baud)
    return {"connecting": body.device}


@router.post("/disconnect")
def disconnect(c: AppContext = Depends(ctx)):
    c.conn.disconnect()
    c.event("disconnect")
    return {"ok": True}


@router.get("/status")
def status(c: AppContext = Depends(ctx)):
    return c.snapshot()


# ---------------------------------------------------------------- checklist (G-04)
@router.get("/checklist")
def checklist(c: AppContext = Depends(ctx)):
    items = c.checklist(max_age=0)
    return {"items": [i.to_dict() for i in items], "all_ok": all_ok(items), "no_rtk_mode": c.no_rtk_mode}


class NoRtkBody(BaseModel):
    no_rtk: bool


@router.post("/checklist/mode")
def checklist_mode(body: NoRtkBody, c: AppContext = Depends(ctx)):
    c.no_rtk_mode = body.no_rtk
    c.event("checklist_mode", no_rtk=body.no_rtk)
    return checklist(c)


# ---------------------------------------------------------------- aksi (G-03, PRD 6.7)
class TokenBody(BaseModel):
    action: str


@router.post("/action/token")
def token(body: TokenBody, c: AppContext = Depends(ctx)):
    """Dipanggil UI SETELAH pengguna mengonfirmasi dialog / slide-to-confirm."""
    with api_errors():
        return {"token": c.tokens.issue(body.action), "ttl_s": c.tokens.ttl}


class ArmBody(BaseModel):
    token: str
    override: bool = False
    override_token: str | None = None


@router.post("/action/arm")
def arm(body: ArmBody, c: AppContext = Depends(ctx)):
    with api_errors():
        require_connected(c)
        c.tokens.consume("arm", body.token)
        items = c.checklist(max_age=0)
        if not all_ok(items):
            failed = [i.label for i in items if not i.ok]
            if not body.override:
                raise HTTPException(409, "Checklist belum hijau: " + ", ".join(failed))
            c.tokens.consume("arm_override", body.override_token)  # konfirmasi ganda
            c.event("arm_override", failed=failed)
        c.conn.arm()
        c.event("arm", override=body.override)
        return {"ok": True}


def _flying(c: AppContext) -> bool:
    s = c.conn.state
    return s.armed and (s.alt_rel > 1.0 or s.groundspeed > 1.0)


class DisarmBody(BaseModel):
    token: str
    emergency: bool = False
    token2: str | None = None


@router.post("/action/disarm")
def disarm(body: DisarmBody, c: AppContext = Depends(ctx)):
    """Disarm saat terbang diblokir kecuali darurat dengan konfirmasi ganda."""
    with api_errors():
        require_connected(c)
        if body.emergency:
            c.tokens.consume("emergency_disarm", body.token)
            c.tokens.consume("emergency_disarm_2", body.token2)
            c.conn.disarm(force=True)
            c.event("emergency_disarm", alt=c.conn.state.alt_rel)
            return {"ok": True, "emergency": True}
        c.tokens.consume("disarm", body.token)
        if _flying(c):
            raise HTTPException(409, "Drone sedang terbang - disarm diblokir. Gunakan LAND/RTL, "
                                     "atau tombol darurat (konfirmasi ganda).")
        c.conn.disarm()
        c.event("disarm")
        return {"ok": True}


class ModeBody(BaseModel):
    mode: str
    token: str


@router.post("/action/mode")
def mode(body: ModeBody, c: AppContext = Depends(ctx)):
    with api_errors():
        require_connected(c)
        c.tokens.consume("mode", body.token)
        c.conn.set_mode(body.mode)
        c.event("mode", mode=body.mode.upper())
        return {"ok": True}


class TakeoffBody(BaseModel):
    alt: float = Field(..., gt=0, le=100)
    token: str


@router.post("/action/takeoff")
def takeoff(body: TakeoffBody, c: AppContext = Depends(ctx)):
    """Takeoff mode GUIDED. Drone harus sudah ARM (lewat tombol Arm + checklist)."""
    with api_errors():
        require_connected(c)
        c.tokens.consume("takeoff", body.token)
        if not c.conn.state.armed:
            raise HTTPException(409, "Drone belum ARM")
        c.conn.set_mode("GUIDED")
        c.conn.takeoff(body.alt)
        c.event("takeoff", alt=body.alt)
        return {"ok": True}


class TokenOnly(BaseModel):
    token: str


@router.post("/action/auto")
def auto(body: TokenOnly, c: AppContext = Depends(ctx)):
    """Mulai misi AUTO. Misi harus sudah terunggah & terverifikasi."""
    with api_errors():
        require_connected(c)
        c.tokens.consume("auto", body.token)
        if not c.mission_status.verified:
            raise HTTPException(409, "Misi belum terunggah/terverifikasi")
        c.conn.set_mode("AUTO")
        if c.conn.state.armed:
            c.conn.mission_start()
        c.event("auto", mission=c.mission_status.name, items=c.mission_status.planned_count)
        return {"ok": True}


@router.post("/action/rtl")
def rtl(c: AppContext = Depends(ctx)):
    """RTL: satu klik, tanpa token (PRD 6.7 - selalu terlihat dan bisa diklik)."""
    with api_errors():
        require_connected(c)
        c.conn.set_mode("RTL")
        c.event("rtl")
        return {"ok": True}


@router.post("/action/land")
def land(c: AppContext = Depends(ctx)):
    with api_errors():
        require_connected(c)
        c.conn.set_mode("LAND")
        c.event("land")
        return {"ok": True}


# ---------------------------------------------------------------- drop (M-04, PRD 6.6)
def _drop_cfg(c: AppContext):
    m = c.merged_active()
    if not m or not m.gcs.drop:
        raise HTTPException(400, "Konfigurasi drop tidak ada di preset Misi profil aktif")
    return m.gcs.drop


def _actuate(c: AppContext, open_: bool) -> None:
    cfg = _drop_cfg(c)
    if cfg.method == "gripper":
        c.conn.gripper(cfg.gripper_id, release=open_)
        c.drop_status.last_pwm = 0 if open_ else 1
    else:
        pwm = cfg.pwm_open if open_ else cfg.pwm_close
        c.conn.set_servo(cfg.servo_channel, pwm)
        c.drop_status.last_pwm = pwm


@router.post("/action/drop")
def drop(body: TokenOnly, c: AppContext = Depends(ctx)):
    """Drop manual (slide-to-confirm). Servo buka → tunggu hold_open_s → tutup. Posisi dicatat."""
    with api_errors():
        require_connected(c)
        c.tokens.consume("drop", body.token)
        cfg = _drop_cfg(c)
        _actuate(c, True)
        s = c.conn.state
        ev = {"lat": s.lat, "lon": s.lon, "alt_rel": s.alt_rel, "mode": s.mode, "t": time.time()}
        c.drop_status.events.append(ev)
        c.event("drop_manual", **ev)

        def _close() -> None:
            try:
                _actuate(c, False)
                c.event("drop_close")
            except Exception as e:  # noqa: BLE001
                c.event("drop_close_error", error=str(e))
        threading.Timer(cfg.hold_open_s, _close).start()
        return {"ok": True, **ev}


class ServoTestBody(BaseModel):
    position: str  # open | close
    token: str


@router.post("/action/servo-test")
def servo_test(body: ServoTestBody, c: AppContext = Depends(ctx)):
    """Uji servo di darat - hanya saat DISARMED."""
    with api_errors():
        require_connected(c)
        c.tokens.consume("servo_test", body.token)
        if c.conn.state.armed:
            raise HTTPException(409, "Uji servo hanya boleh saat DISARMED")
        if body.position not in ("open", "close"):
            raise HTTPException(400, "position harus open atau close")
        _actuate(c, body.position == "open")
        # "Sudah diuji" = servo pernah dibuka lalu ditutup lagi lewat uji di darat.
        if body.position == "open":
            c.drop_status.test_opened = True
        elif c.drop_status.test_opened:
            c.drop_status.tested = True
        c._checklist_cache = (0.0, [])  # noqa: SLF001
        c.event("servo_test", position=body.position, pwm=c.drop_status.last_pwm)
        return {"ok": True, "pwm": c.drop_status.last_pwm}


# ---------------------------------------------------------------- RTK (R-01..R-04)
class RtkStartBody(BaseModel):
    port: str
    baud: int = 115200
    configure: bool = True


@router.post("/rtk/start")
def rtk_start(body: RtkStartBody, c: AppContext = Depends(ctx)):
    try:
        c.rtk.start(body.port, body.baud, body.configure)
    except Exception as e:  # serial error
        raise HTTPException(400, f"Gagal membuka base RTK: {e}") from e
    c.event("rtk_start", port=body.port, baud=body.baud)
    return c.rtk.status()


@router.post("/rtk/stop")
def rtk_stop(c: AppContext = Depends(ctx)):
    c.rtk.stop()
    c.event("rtk_stop")
    return c.rtk.status()


@router.get("/rtk/status")
def rtk_status(c: AppContext = Depends(ctx)):
    return c.rtk.status()


class SurveyBody(BaseModel):
    duration_s: int = Field(120, ge=10, le=86400)
    accuracy_m: float = Field(2.0, gt=0, le=50)


@router.post("/rtk/survey")
def rtk_survey(body: SurveyBody, c: AppContext = Depends(ctx)):
    try:
        c.rtk.start_survey(body.duration_s, body.accuracy_m)
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    c.event("rtk_survey", duration_s=body.duration_s, accuracy_m=body.accuracy_m)
    return {"ok": True}


@router.post("/rtk/save-base")
def rtk_save(c: AppContext = Depends(ctx)):
    try:
        data = c.rtk.save_base()
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    c.event("rtk_save_base", **data)
    return data


@router.post("/rtk/use-base")
def rtk_use(c: AppContext = Depends(ctx)):
    try:
        data = c.rtk.use_fixed_position()
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    c.event("rtk_use_base", **data)
    return data


# ---------------------------------------------------------------- log (L-01)
@router.get("/logs/recent")
def logs_recent(n: int = 100, c: AppContext = Depends(ctx)):
    return {"file": c.log.path.name, "entries": c.log.tail(n)}


@router.get("/logs/files")
def logs_files(c: AppContext = Depends(ctx)):
    return {"files": c.log.list_files()}


# ---------------------------------------------------------------- ekspor log riset (L-02)
def _session_file(c: AppContext, file: str | None):
    name = file or c.log.path.name
    if name not in c.log.list_files():
        raise HTTPException(404, f"log sesi '{name}' tidak ditemukan")
    return c.log.folder / name


def _summary(c: AppContext, file: str | None):
    path = _session_file(c, file)
    m = c.merged_active()
    min_v = m.gcs.min_battery_v if m else None
    return summarize(read_entries(path), path.name, min_v), (m.unit if m else None)


@router.get("/logs/summary")
def logs_summary(file: str | None = None, c: AppContext = Depends(ctx)):
    """Ringkasan penerbangan satu sesi + temuan otomatis (kandidat isi 'Masalah')."""
    s, unit = _summary(c, file)
    return s.to_dict() | {"unit": unit, "current": s.file == c.log.path.name}


class ExportBody(BaseModel):
    file: str | None = None
    lr_id: str = ""
    judul: str = ""
    penulis: str = ""
    masalah: str = ""
    sebab: str = ""
    solusi: str = ""
    evaluasi: str = ""


@router.post("/logs/export")
def logs_export(body: ExportBody, c: AppContext = Depends(ctx)):
    """Bangun entri log riset (Markdown, format masalah / sebab / solusi / evaluasi)."""
    s, unit = _summary(c, body.file)
    form = ResearchForm(**body.model_dump(exclude={"file"}))
    md = to_markdown(s, form, unit)
    lr = (body.lr_id.strip() or s.to_dict()["suggested_id"])
    c.event("log_export", file=s.file, lr_id=lr)
    return {"markdown": md, "filename": f"{lr}.md"}
