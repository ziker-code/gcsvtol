"""Upload satu klik + read-back verifikasi (PRD P-01, P-05, P-06, 5.5).

Alur (sesuai PRD 5.5):
1. Drone harus disarmed; jika armed → UploadBlocked.
2. Unduh semua parameter → snapshot "sebelum".
3. (Validasi preset dilakukan pemanggil sebelum memanggil uploader.)
4. Diff → hanya baris `change` yang dicentang yang dikirim.
5. Kirim PARAM_SET satu per satu, cocokkan balasan PARAM_VALUE, retry maks 3x.
6. Jika ada parameter butuh reboot → reboot → tunggu heartbeat → unduh ulang.
7. Ulangi 5-6 bila muncul parameter baru (mis. INS_HNTCH_* setelah INS_HNTCH_ENABLE=1), maks 3 putaran.
8. Verifikasi akhir seluruh preset vs drone → hijau / kuning / merah.
9. Simpan snapshot "sesudah" + laporan di history/<unit>/.

Uploader tidak tahu MAVLink; ia memakai antarmuka `ParamTransport` sehingga bisa dites dengan
drone palsu (tests/fakes.py) dan dipakai dengan koneksi sungguhan (connection/manager.py).
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Protocol

from .denylist import Denylist
from .diff import compute_diff, values_equal
from .history import History
from .models import GcsSettings, MergedParam, MergedPreset

MAX_RETRIES = 3
MAX_ROUNDS = 3


class UploadBlocked(Exception):
    """Upload ditolak sebelum mulai (armed, preset tidak valid, tidak terhubung)."""


class TransportError(Exception):
    """Koneksi putus / tidak ada respons saat upload."""


class ParamTransport(Protocol):
    def is_armed(self) -> bool: ...
    def fetch_all_params(self, progress: Callable[[int, int], None] | None = None) -> dict[str, float]: ...
    def set_param(self, name: str, value: float) -> float | None: ...
    def reboot_and_wait(self) -> bool: ...
    def firmware_version(self) -> str | None: ...


ProgressFn = Callable[[dict], None]


@dataclass
class ParamResult:
    name: str
    target: float
    before: float | None
    after: float | None = None
    result: str = "pending"  # ok | failed | skipped_user | denied | unknown | same
    attempts: int = 0
    layer: str = ""
    reboot: bool = False
    note: str = ""


@dataclass
class UploadReport:
    profile: str
    unit: str
    started: str
    finished: str = ""
    firmware: str | None = None
    result: str = "pending"  # hijau | kuning | merah | terputus
    rounds: int = 0
    rebooted: bool = False
    reboot_pending: bool = False
    snapshot_before: str | None = None
    snapshot_after: str | None = None
    report_file: str | None = None
    message: str = ""
    params: list[ParamResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        counts: dict[str, int] = {}
        for p in self.params:
            counts[p.result] = counts.get(p.result, 0) + 1
        d["counts"] = counts
        return d


def merged_from_params(params: dict[str, float], unit: str, label: str) -> MergedPreset:
    """Bungkus snapshot .param menjadi MergedPreset agar bisa di-rollback lewat uploader yang sama."""
    return MergedPreset(
        profile=label, unit=unit, layers=[label], firmware={},
        params={n: MergedParam(name=n, value=v, status=None, alasan=f"rollback dari {label}", layer=label)
                for n, v in sorted(params.items())},
        gcs=GcsSettings(),
    )


class Uploader:
    def __init__(self, transport: ParamTransport, denylist: Denylist, history: History | None = None,
                 progress: ProgressFn | None = None):
        self.t = transport
        self.denylist = denylist
        self.history = history
        self._progress = progress or (lambda e: None)

    def _emit(self, phase: str, message: str, **kw) -> None:
        self._progress({"phase": phase, "message": message, **kw})

    def run(self, merged: MergedPreset, selected: set[str] | None = None, allow_reboot: bool = True,
            skip_reboot_for: set[str] | None = None) -> UploadReport:
        """Jalankan upload. `selected` = nama parameter yang dicentang (None = semua yang berbeda)."""
        rep = UploadReport(profile=merged.profile, unit=merged.unit, started=time.strftime("%Y-%m-%d %H:%M:%S"))
        stamp = History.stamp()

        if self.t.is_armed():
            raise UploadBlocked("Drone dalam keadaan ARMED - upload parameter diblokir")

        rep.firmware = self.t.firmware_version()
        self._emit("snapshot", "Mengunduh semua parameter (snapshot sebelum)")
        try:
            before = self.t.fetch_all_params(lambda i, n: self._emit("snapshot", "Unduh parameter", done=i, total=n))
        except TransportError as e:
            raise UploadBlocked(f"Gagal mengunduh parameter: {e}") from e
        if self.history:
            rep.snapshot_before = self.history.save_snapshot(
                merged.unit, stamp, "sebelum", before, f"Snapshot sebelum upload profil {merged.profile}").name

        results: dict[str, ParamResult] = {
            n: ParamResult(name=n, target=p.value, before=before.get(n), layer=p.layer, reboot=p.reboot)
            for n, p in merged.params.items()
        }
        current = dict(before)
        failed: set[str] = set()
        try:
            current = self._upload_rounds(merged, current, selected, allow_reboot, results, failed, rep)
            self._emit("verify", "Verifikasi akhir (read-back seluruh parameter)")
            after = self.t.fetch_all_params(lambda i, n: self._emit("verify", "Unduh parameter", done=i, total=n))
        except TransportError as e:
            rep.result = "terputus"
            rep.message = f"Koneksi terputus saat upload: {e}. Jalankan upload lagi; diff akan dihitung ulang dari drone."
            rep.finished = time.strftime("%Y-%m-%d %H:%M:%S")
            rep.params = list(results.values())
            self._save_report(rep, stamp)
            self._emit("done", rep.message, result=rep.result)
            return rep

        self._classify(merged, after, selected, results, failed, rep)
        if self.history:
            rep.snapshot_after = self.history.save_snapshot(
                merged.unit, stamp, "sesudah", after, f"Snapshot sesudah upload profil {merged.profile}").name
        rep.finished = time.strftime("%Y-%m-%d %H:%M:%S")
        rep.params = sorted(results.values(), key=lambda r: (r.result != "failed", r.result, r.name))
        self._save_report(rep, stamp)
        self._emit("done", rep.message, result=rep.result)
        return rep

    # ------------------------------------------------------------------
    def _upload_rounds(self, merged, current, selected, allow_reboot, results, failed, rep) -> dict[str, float]:
        for rnd in range(1, MAX_ROUNDS + 1):
            rep.rounds = rnd
            rows = compute_diff(merged, current, self.denylist)
            unknown_before = {r.name for r in rows if r.action == "unknown"}
            to_send = [r for r in rows if r.action == "change" and r.name not in failed
                       and (selected is None or r.name in selected or r.name in unknown_before_round(results))]
            if not to_send:
                break
            sent_reboot = False
            for i, r in enumerate(to_send, 1):
                if self.t.is_armed():
                    raise UploadBlocked("Drone ter-ARM saat upload - upload dihentikan")
                res = results[r.name]
                self._emit("upload", f"PARAM_SET {r.name} = {r.new:g}", done=i, total=len(to_send),
                           param=r.name, round=rnd)
                ok = False
                for attempt in range(1, MAX_RETRIES + 1):
                    res.attempts += 1
                    echo = self.t.set_param(r.name, r.new)
                    if echo is not None and values_equal(echo, r.new):
                        current[r.name] = echo
                        ok = True
                        break
                    if echo is not None:
                        current[r.name] = echo
                if not ok:
                    failed.add(r.name)
                    res.note = f"tidak terverifikasi setelah {MAX_RETRIES} percobaan"
                elif r.reboot:
                    sent_reboot = True

            if sent_reboot:
                if not allow_reboot:
                    rep.reboot_pending = True
                    break
                self._emit("reboot", "Parameter butuh reboot - mengirim perintah reboot dan menunggu heartbeat")
                if not self.t.reboot_and_wait():
                    raise TransportError("drone tidak kembali setelah reboot")
                rep.rebooted = True
                current = self.t.fetch_all_params(
                    lambda i, n: self._emit("reboot", "Unduh ulang parameter", done=i, total=n))
            elif unknown_before:
                # Parameter baru bisa muncul setelah fitur diaktifkan → refresh daftar parameter.
                self._emit("refresh", "Menyegarkan daftar parameter (cek parameter baru)")
                current = self.t.fetch_all_params()
            else:
                # Tidak ada yang bisa berubah lagi selain verifikasi.
                continue
            appeared = unknown_before - {r.name for r in compute_diff(merged, current, self.denylist)
                                         if r.action == "unknown"}
            for n in appeared:
                results[n].note = "muncul setelah refresh/reboot"
        return current

    def _classify(self, merged, after, selected, results, failed, rep) -> None:
        final_rows = {r.name: r for r in compute_diff(merged, after, self.denylist, include_same=True)}
        for name, res in results.items():
            row = final_rows[name]
            res.after = after.get(name)
            if row.action == "same":
                res.result = "ok" if res.attempts else "same"
            elif row.action == "denied":
                res.result = "denied"
                res.note = res.note or "ada di denylist - tidak pernah diunggah"
            elif row.action == "unknown":
                res.result = "unknown"
                res.note = res.note or "tidak dikenal firmware drone - dilewati"
            elif selected is not None and name not in selected and not res.attempts:
                res.result = "skipped_user"
                res.note = "tidak dicentang pengguna"
            elif rep.reboot_pending and res.reboot:
                res.result = "skipped_user"
                res.note = "menunggu reboot manual"
            else:
                res.result = "failed"
                res.note = res.note or "nilai di drone tidak cocok dengan preset"
        vals = [r.result for r in results.values()]
        if any(v in ("failed", "unknown") for v in vals):
            rep.result = "merah"
            rep.message = "Ada parameter gagal/tidak dikenal - cek laporan sebelum terbang"
        elif any(v in ("skipped_user", "denied") for v in vals) or rep.reboot_pending:
            rep.result = "kuning"
            rep.message = "Selesai, ada parameter yang sengaja dilewati"
        else:
            rep.result = "hijau"
            rep.message = "Semua parameter preset cocok dengan drone"

    def _save_report(self, rep: UploadReport, stamp: str) -> None:
        if not self.history:
            return
        rep.report_file = f"{stamp}-laporan.json"
        self.history.save_report(rep.unit, stamp, rep.to_dict())


def unknown_before_round(results: dict[str, ParamResult]) -> set[str]:
    """Parameter yang baru muncul setelah refresh/reboot ikut dikirim walau tidak dicentang
    (pengguna tidak bisa mencentangnya karena belum ada saat diff awal)."""
    return {n for n, r in results.items() if r.note == "muncul setelah refresh/reboot"}
