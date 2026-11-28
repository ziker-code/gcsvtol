"""Endpoint Preset Manager (tab Setup): snapshot, diff, upload, simpan ke preset, riwayat, rollback."""
from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

from ..presets.editor import EditConflict, EditRejected, ParamEdit, edit_params, file_hash, replace_raw
from ..presets.history import format_param_file
from ..presets.models import ParamStatus
from ..presets.validator import validate_layer
from ..presets.uploader import Uploader, merged_from_params
from ..presets.writer import SaveItem, SaveRejected, save_to_layer
from .context import AppContext
from .deps import api_errors, ctx, require_connected

router = APIRouter(prefix="/api", tags=["preset"])


# ---------------------------------------------------------------- parameter drone (P-01)
@router.get("/params")
def get_params(refresh: bool = False, save: bool = False, c: AppContext = Depends(ctx)):
    """Snapshot parameter drone. refresh=true → unduh ulang semua dari drone."""
    with api_errors():
        if refresh or not c.conn.params:
            require_connected(c)
            params = c.conn.fetch_all_params(
                lambda i, n: c.hub.publish({"type": "params_progress", "done": i, "total": n}))
            c.conn.params.update(params)
        params = dict(c.conn.params)
        saved = None
        if save:
            unit = c.merged_active().unit if c.merged_active() else "tanpa-profil"
            saved = c.history.save_snapshot(unit, c.history.stamp(), "snapshot", params,
                                            f"Snapshot manual, firmware {c.conn.state.firmware}").name
            c.event("snapshot", unit=unit, file=saved, count=len(params))
        return {"count": len(params), "firmware": c.conn.state.firmware, "saved": saved, "params": params}


@router.get("/params/download.param", response_class=PlainTextResponse)
def download_params(c: AppContext = Depends(ctx)):
    return format_param_file(c.conn.params, f"KRTI GCS snapshot, firmware {c.conn.state.firmware}")


@router.get("/meta/{name}")
def param_meta(name: str, c: AppContext = Depends(ctx)):
    info = c.presets.metadata_for(c.conn.state.firmware).get(name.upper())
    if info is None:
        raise HTTPException(404, "parameter tidak ada di metadata")
    return info.to_dict()


# ---------------------------------------------------------------- preset & profil
@router.get("/presets")
def list_presets(c: AppContext = Depends(ctx)):
    return {
        "profiles": [{"profile": p.profile, "description": p.description, "unit": p.unit_id, "layers": p.layers}
                     for p, _ in c.store.profiles.values()],
        "layers": [{"layer": l.layer.layer, "kind": l.layer.kind, "firmware": l.layer.firmware,
                    "description": l.layer.description, "params": len(l.layer.params),
                    "file": l.path.relative_to(c.store.root).as_posix()} for l in c.store.layers.values()],
        "errors": c.store.errors,
        "denylist": c.store.denylist.patterns,
        "active_profile": c.active_profile,
    }


@router.post("/presets/reload")
def reload_presets(c: AppContext = Depends(ctx)):
    c.invalidate_presets()
    return list_presets(c)


class ActiveProfile(BaseModel):
    profile: str


@router.post("/profile/active")
def set_active(body: ActiveProfile, c: AppContext = Depends(ctx)):
    with api_errors():
        c.store.get_profile(body.profile)
    c.active_profile = body.profile
    c._merged_cache = (None, None, None)  # noqa: SLF001
    c.event("profile_active", profile=body.profile)
    return {"active_profile": body.profile}


@router.get("/presets/merged/{profile}")
def merged(profile: str, c: AppContext = Depends(ctx)):
    with api_errors():
        res = c.presets.assemble(profile, c.conn.state.firmware)
    return {"merged": res.merged.model_dump(), "issues": [i.to_dict() for i in res.issues], "valid": res.ok}


class DiffBody(BaseModel):
    profile: str
    include_same: bool = False
    refresh: bool = False


@router.post("/presets/diff")
def diff(body: DiffBody, c: AppContext = Depends(ctx)):
    """Diff profil vs drone (P-03). Butuh snapshot parameter; refresh=true untuk unduh ulang."""
    with api_errors():
        if body.refresh or not c.conn.params:
            require_connected(c)
            c.conn.params.update(c.conn.fetch_all_params())
        return c.presets.diff(body.profile, dict(c.conn.params), c.conn.state.firmware, body.include_same)


# ---------------------------------------------------------------- upload (P-05, P-06)
class UploadBody(BaseModel):
    profile: str
    selected: list[str] | None = None
    allow_reboot: bool = True
    token: str


def _run_upload(c: AppContext, job, merged, selected, allow_reboot, kind: str) -> None:
    def progress(ev: dict) -> None:
        ev = {"type": "upload_progress", "job": job.id, **ev}
        job.events.append(ev)
        if len(job.events) > 500:
            del job.events[:100]
        c.hub.publish(ev)
    try:
        up = Uploader(c.conn, c.store.denylist, c.history, progress)
        rep = up.run(merged, set(selected) if selected is not None else None, allow_reboot)
        job.report = rep.to_dict()
        job.status = "done"
        c.conn.params.update({p.name: p.after for p in rep.params if p.after is not None})
        c.event(kind, profile=merged.profile, unit=merged.unit, result=rep.result, report=rep.report_file,
                counts=job.report["counts"])
    except Exception as e:  # noqa: BLE001 - laporkan apa pun ke UI
        job.status = "error"
        job.error = str(e)
        c.event(kind + "_error", profile=merged.profile, error=str(e))
        c.hub.publish({"type": "upload_progress", "job": job.id, "phase": "error", "message": str(e)})
    finally:
        c._checklist_cache = (0.0, [])  # noqa: SLF001
        c.busy.release()


@router.post("/presets/upload")
def upload(body: UploadBody, c: AppContext = Depends(ctx)):
    """Upload satu klik + verifikasi. Progres dikirim via WebSocket (type=upload_progress)."""
    with api_errors():
        require_connected(c)
        c.tokens.consume("upload_params", body.token)
        if c.conn.state.armed:
            raise HTTPException(409, "Drone ARMED - upload parameter diblokir")
        res = c.presets.assemble(body.profile, c.conn.state.firmware)
        if not res.ok:
            errs = [i.message for i in res.issues if i.level == "error"]
            raise HTTPException(400, "Preset tidak valid: " + "; ".join(errs[:5]))
        if not c.busy.acquire(blocking=False):
            raise HTTPException(409, "Ada operasi lain yang sedang berjalan")
        job = c.new_job(body.profile)
        c.event("upload_start", profile=body.profile, selected=body.selected, allow_reboot=body.allow_reboot)
        threading.Thread(target=_run_upload, args=(c, job, res.merged, body.selected, body.allow_reboot, "upload"),
                         daemon=True).start()
        return {"job": job.id}


@router.get("/presets/upload/{job_id}")
def upload_status(job_id: str, c: AppContext = Depends(ctx)):
    job = c.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "job tidak ditemukan")
    return {"id": job.id, "status": job.status, "error": job.error, "report": job.report,
            "events": job.events[-50:]}


# ---------------------------------------------------------------- simpan ke preset (P-09)
class SaveEntry(BaseModel):
    name: str
    status: ParamStatus = ParamStatus.dites
    alasan: str
    log: str | None = None
    value: float | None = None  # default: nilai drone saat ini


class SaveBody(BaseModel):
    layer: str
    items: list[SaveEntry]


@router.post("/presets/save")
def save_from_drone(body: SaveBody, c: AppContext = Depends(ctx)):
    with api_errors():
        loaded = c.store.get_layer(body.layer)
        items = []
        for e in body.items:
            name = e.name.upper()
            value = e.value if e.value is not None else c.conn.params.get(name)
            if value is None:
                raise HTTPException(400, f"{name}: nilai drone belum diketahui - unduh parameter dulu")
            items.append(SaveItem(name, value, e.status, e.alasan, e.log))
        try:
            changed = save_to_layer(loaded.path, items, c.store.denylist)
        except SaveRejected as e:
            raise HTTPException(400, str(e)) from e
        c.invalidate_presets()
        c.event("preset_save", layer=body.layer, file=str(loaded.path.name),
                params={i.name: i.value for i in items})
        return {"changed": changed, "file": loaded.path.relative_to(c.store.root).as_posix(),
                "hint": "Commit perubahan ke Git agar bisa direview (git add presets && git commit)"}


# ---------------------------------------------------------------- riwayat & rollback (P-08)
@router.get("/history")
def history_units(c: AppContext = Depends(ctx)):
    return {"units": c.history.list_units()}


@router.get("/history/{unit}")
def history(unit: str, c: AppContext = Depends(ctx)):
    with api_errors():
        return {"unit": unit, "entries": c.history.list_entries(unit)}


@router.get("/history/{unit}/{filename}")
def history_file(unit: str, filename: str, c: AppContext = Depends(ctx)):
    with api_errors():
        return FileResponse(c.history.read_file(unit, filename))


class RollbackBody(BaseModel):
    file: str
    token: str
    allow_reboot: bool = True


@router.post("/history/{unit}/rollback")
def rollback(unit: str, body: RollbackBody, c: AppContext = Depends(ctx)):
    """Kembalikan drone ke snapshot tertentu (parameter denylist tetap tidak disentuh)."""
    with api_errors():
        require_connected(c)
        c.tokens.consume("rollback", body.token)
        params = c.history.load_snapshot(unit, body.file)
        params = {n: v for n, v in params.items() if not c.store.denylist.is_denied(n)}
        meta = c.presets.metadata_for(c.conn.state.firmware)
        def _skip(n: str) -> bool:
            info = meta.get(n)
            return bool(info and (info.readonly or info.calibration))
        params = {n: v for n, v in params.items() if not _skip(n)}
        merged = merged_from_params(params, unit, f"snapshot:{body.file}")
        for p in merged.params.values():
            p.reboot = meta.needs_reboot(p.name)
        if not c.busy.acquire(blocking=False):
            raise HTTPException(409, "Ada operasi lain yang sedang berjalan")
        job = c.new_job(merged.profile)
        c.event("rollback_start", unit=unit, file=body.file)
        threading.Thread(target=_run_upload, args=(c, job, merged, None, body.allow_reboot, "rollback"),
                         daemon=True).start()
        return {"job": job.id}


# ---------------------------------------------------------------- editor preset (P-10)
def _editor_meta(c: AppContext):
    fw = c.conn.state.firmware
    return c.presets.metadata_for(fw), fw or f"ArduCopter {c.presets.default_firmware}"


@router.get("/presets/layer/{name}")
def get_layer(name: str, c: AppContext = Depends(ctx)):
    """Isi satu lapisan untuk editor: parameter + info metadata + teks YAML mentah + hash file."""
    with api_errors():
        loaded = c.store.get_layer(name)
    meta, target = _editor_meta(c)
    layer = loaded.layer
    params = []
    for pname, p in layer.params.items():
        info = meta.get(pname)
        params.append({
            "name": pname, "value": p.value, "status": p.status.value, "alasan": p.alasan, "log": p.log,
            "reboot": p.reboot, "drone": c.conn.params.get(pname),
            "meta": info.to_dict() if info else None,
        })
    issues = validate_layer(layer, c.store.denylist, meta, target)
    return {
        "layer": layer.layer, "kind": layer.kind, "firmware": layer.firmware, "description": layer.description,
        "file": loaded.path.relative_to(c.store.root).as_posix(), "hash": file_hash(loaded.path),
        "raw": loaded.path.read_text(encoding="utf-8"), "params": params,
        "gcs": layer.gcs.model_dump(exclude_none=True) if layer.gcs else None,
        "issues": [i.to_dict() for i in issues], "metadata_firmware": meta.firmware,
        "used_by": [p.profile for p, _ in c.store.profiles.values() if name in p.layers],
        "denylist": c.store.denylist.patterns,
    }


class EditEntry(BaseModel):
    name: str
    value: float
    status: ParamStatus
    alasan: str
    log: str | None = None
    reboot: bool | None = None


class EditBody(BaseModel):
    hash: str
    upserts: list[EditEntry] = []
    deletes: list[str] = []


class RawBody(BaseModel):
    hash: str
    text: str


def _edit_response(c: AppContext, name: str, loaded, res, mode: str) -> dict:
    c.invalidate_presets()
    if res.changed or res.deleted:
        c.event("preset_edit", layer=name, file=loaded.path.name, mode=mode, changed=res.changed, deleted=res.deleted)
    return {"changed": res.changed, "deleted": res.deleted, "hash": res.hash,
            "warnings": [i.to_dict() for i in res.issues], "file": loaded.path.relative_to(c.store.root).as_posix(),
            "hint": "Commit perubahan ke Git agar bisa direview (git add presets && git commit)"}


def _edit_errors(e: Exception):
    if isinstance(e, EditConflict):
        return HTTPException(409, str(e))
    detail = {"message": str(e), "issues": [i.to_dict() for i in getattr(e, "issues", [])]}
    return HTTPException(400, detail)


@router.put("/presets/layer/{name}")
def edit_layer(name: str, body: EditBody, c: AppContext = Depends(ctx)):
    """Tambah/ubah/hapus parameter satu lapisan. Ditolak seluruhnya jika ada satu pelanggaran."""
    with api_errors():
        loaded = c.store.get_layer(name)
    meta, target = _editor_meta(c)
    edits = [ParamEdit(e.name, e.value, e.status, e.alasan, e.log, e.reboot) for e in body.upserts]
    try:
        res = edit_params(loaded.path, loaded.layer.kind or "unit", edits, body.deletes, c.store.denylist, meta,
                          target, body.hash)
    except (EditRejected, EditConflict) as e:
        raise _edit_errors(e) from e
    return _edit_response(c, name, loaded, res, "form")


@router.put("/presets/layer/{name}/raw")
def edit_layer_raw(name: str, body: RawBody, c: AppContext = Depends(ctx)):
    """Mode Lanjutan: simpan teks YAML penuh (tetap divalidasi, aturan final & denylist berlaku)."""
    with api_errors():
        loaded = c.store.get_layer(name)
    meta, target = _editor_meta(c)
    try:
        res = replace_raw(loaded.path, loaded.layer.kind or "unit", body.text, c.store.denylist, meta, target,
                          body.hash)
    except (EditRejected, EditConflict) as e:
        raise _edit_errors(e) from e
    return _edit_response(c, name, loaded, res, "yaml")
