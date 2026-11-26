# KRTI GCS & Preset Manager

Ground control station milik tim VTOL IPB Robotic Club untuk **memasang konfigurasi drone lengkap
dengan satu klik**, lalu langsung dipakai untuk terbang otonom, RTK, dan misi dropping P3K KRTI.

- **Preset Manager**: preset parameter berlapis (base → frame → hardware → misi → unit), diff dengan drone,
  upload satu klik + verifikasi read-back, reboot terpandu, riwayat snapshot & rollback.
- **GCS Misi**: telemetri, checklist pra-terbang, status & relay RTK, misi waypoint + drop, aksi dengan pengaman.

Aplikasi berjalan lokal di laptop (backend Python + UI di browser), **tanpa cloud, tanpa biaya, bisa offline**.
Tidak menggantikan firmware ArduPilot maupun kalibrasi di Mission Planner.

> Dokumen terkait: [PRD → planning](docs/PLANNING.md) · [log implementasi](docs/IMPLEMENTATION_LOG.md) ·
> [cara menambah preset](docs/MENAMBAH_PRESET.md) · [uji SITL & mini sim](docs/SITL.md)

---

## 1. Instalasi (sekali per laptop)

Butuh **Python 3.11+** dan **Node.js 18+** (Node hanya untuk mem-build UI).

```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
```
```powershell
cd frontend; npm install; npm run build; cd ..
```

Linux: ganti `.venv\Scripts\python` dengan `.venv/bin/python`.

## 2. Menjalankan

```powershell
.venv\Scripts\python -m krti_gcs
```

Browser terbuka otomatis di http://127.0.0.1:8000. Opsi: `--connect COM5`, `--port 8000`, `--no-browser`.
Dokumentasi API interaktif: http://127.0.0.1:8000/docs

**Coba tanpa drone** (mini simulator, terminal terpisah):

```powershell
.venv\Scripts\python scripts\mini_sim.py
```

lalu di bar atas isi `udp:0.0.0.0:14550` → **Hubungkan**.

**Mode pengembangan UI** (hot reload): jalankan backend seperti di atas, lalu `cd frontend; npm run dev`
dan buka http://localhost:5173.

## 3. Panduan pemula — Skenario 1: drone baru / FC baru (target < 5 menit)

1. Flash ArduCopter 4.6.3 dan **kalibrasi** kompas, akselerometer, radio di **Mission Planner** (tetap di sana).
2. Tutup Mission Planner (port USB hanya boleh dipakai satu aplikasi), jalankan KRTI GCS.
3. Bar atas: pilih port (`auto` atau `COM5`) → **Hubungkan**. Indikator HB hijau = heartbeat < 2 s.
4. Tab **Setup** → pilih profil, mis. `VTOL-01 — 5in + Cube Orange+ + Here3 + ELRS + Misi Drop`.
5. Klik **Bandingkan dengan preset**. Tabel menampilkan hanya parameter yang berbeda, per kategori,
   dengan lapisan asal, status, dan alasan. Baris merah = tidak dikenal firmware (dilewati).
   Hapus centang baris yang tidak ingin diubah.
6. Klik **Upload** → baca dialog (parameter yang butuh reboot ditandai) → **Upload**.
   Aplikasi: snapshot "sebelum" → PARAM_SET satu per satu + cek balasan (retry 3x) → reboot otomatis bila perlu
   → unduh ulang → ulangi untuk parameter yang baru muncul (maks 3 putaran) → verifikasi seluruh preset.
7. Hasil **HIJAU** = semua cocok · **KUNING** = ada yang sengaja dilewati · **MERAH** = ada yang gagal (lihat tabel).
8. Snapshot sebelum/sesudah + laporan tersimpan otomatis di `history/<unit>/` (lihat panel **Riwayat**).

Skenario lain:
- **Setelah tuning**: Setup → *Simpan ke preset* → isi nama parameter, status `dites`, alasan, ID log riset →
  file YAML lapisan Unit ter-update → `git commit` agar direview.
- **Drone crash, FC diganti**: pilih profil unit (mis. VTOL-01) → Bandingkan → Upload. Atau **Rollback** ke snapshot di Riwayat.
- **Cek cepat sebelum terbang**: Setup → *Bandingkan dengan preset* harus "Semua parameter sudah sama".
  Checklist di tab Terbang juga mengecek ini otomatis.

## 4. Hari lomba (Skenario 4)

1. Colok base **Here+** ke laptop (USB). Tab **Terbang** → panel RTK → isi port base (mis. `COM7`) → **Mulai relay**.
2. **Survey-in**: atur durasi & target akurasi → *Survey-in* → tunggu "valid" → *Simpan posisi base*
   (lain kali cukup *Pakai posisi tersimpan*).
3. Hubungkan drone. Panel RTK: status fix, satelit (merah < 10), HDOP (kuning > 1.0), umur koreksi (merah > 5 s), throughput.
4. Tab **Misi**: klik peta untuk waypoint, *Titik drop* untuk target (atau isi koordinat panitia → *Buat template*),
   **Validasi** → **Upload ke drone** (otomatis diunduh ulang & dibandingkan).
5. Tab **Terbang**: uji servo (*Buka* lalu *Tutup*, hanya saat disarmed) → checklist hijau semua →
   **ARM** → **Mulai AUTO** (dialog menampilkan ringkasan misi) → pantau.
6. **LAND / RTL** selalu di bar atas, satu klik. Drop manual dengan **geser untuk DROP**.
   Pilot RC selalu bisa mengambil alih.

### Pengaman (PRD 6.7) — ditegakkan di backend, bukan hanya di UI

| Aksi | Pengaman |
|---|---|
| Arm | checklist hijau + konfirmasi; override butuh konfirmasi ganda (ketik `ARM`) dan dicatat |
| Takeoff / AUTO | konfirmasi + ringkasan misi; AUTO ditolak jika misi belum terverifikasi |
| Drop manual | slide-to-confirm |
| Land / RTL | satu klik, tanpa token, selalu terlihat |
| Disarm saat terbang | diblokir; tombol darurat butuh konfirmasi ganda (ketik `MATIKAN`) |
| Upload parameter / rollback | diblokir saat armed |
| Uji servo | hanya saat disarmed |

Aksi berbahaya memakai **token konfirmasi sekali pakai** (berlaku 20 s, terikat ke aksi).

### Checklist pra-terbang (otomatis)

Parameter cocok preset · GPS RTK Fixed (atau 3D di "mode tanpa RTK") · baterai ≥ `gcs.min_battery_v` ·
failsafe RC/baterai/GCS aktif · misi terunggah & terverifikasi · servo drop sudah diuji & tertutup ·
tidak ada pesan `PreArm:` / flag pre-arm ArduPilot.

## 5. Peta offline

Tile diambil lewat backend (`/tiles/...`) dan disimpan di `tiles_cache/`. **Sebelum ke lapangan (masih online),
buka tab Misi dan geser/zoom di area lapangan** pada zoom yang akan dipakai — tile tersimpan dan peta tetap
jalan tanpa internet. Kebijakan OpenStreetMap melarang unduh massal, jadi tidak ada pengunduh massal.
Sumber tile lain: env `KRTI_TILE_URL` (mis. tile ortofoto lapangan milik tim sendiri).

## 6. Arsitektur

```
Browser (React + Vite + TS, Leaflet)  ──REST /api/* + WebSocket /ws/telemetry (10 Hz)──┐
                                                                                         │
FastAPI (satu proses Python)                                                             ▼
  connection/  ConnectionManager: pymavlink, serial/UDP/TCP, auto-detect, heartbeat GCS 1 Hz,
               reconnect otomatis, stream rate (attitude 10 Hz, posisi 5 Hz, status 1-2 Hz),
               protokol parameter & COMMAND_ACK. SATU-SATUNYA pemilik port drone.
  presets/     store (YAML+Pydantic) → merge berlapis → validator (denylist, rentang, read-only,
               kalibrasi, log riset, versi firmware) → diff → uploader → history / writer (simpan ke preset)
  rtk/         StreamSplitter (RTCM3 + UBX) → RtcmFragmenter (GPS_RTCM_DATA ≤180 B, maks 4 fragmen)
               → dikirim lewat ConnectionManager; survey-in & posisi tetap (UBX CFG-TMODE3)
  mission/     model → template KRTI → validasi (geofence, ketinggian, jarak) → builder item MAVLink
               → protokol upload/download + perbandingan → file JSON / .waypoints
  safety/      checklist pra-terbang, token konfirmasi
  logs/        log sesi JSONL (perintah, upload, event, STATUSTEXT, posisi saat drop)
  api/         routes_presets, routes_mission, routes_flight, tiles, hub WebSocket
```

Prinsip: logika inti (merge/diff/validasi/builder) adalah **fungsi murni**; I/O (uploader, misi) memakai
antarmuka `ParamTransport`/`Link` sehingga dites dengan drone palsu tanpa hardware.

### Struktur repo

```
backend/krti_gcs/   kode backend (lihat di atas); data/param_meta/ = metadata parameter ArduCopter 4.6.3
frontend/src/       UI: tabs/SetupTab, MissionTab, FlyTab; components/ StatusBar, MapView, Confirm, SlideToConfirm
presets/            preset YAML (lihat docs/MENAMBAH_PRESET.md)
history/            snapshot & laporan upload per unit (dibuat otomatis; di-commit sebagai catatan riset)
missions/           file misi tersimpan
logs/sessions/      log sesi GCS (JSONL)
scripts/            build_param_metadata.py, mini_sim.py
tests/              unit test + integrasi MAVLink dengan mini sim
docs/               planning, log implementasi, panduan
```

### Endpoint utama (PRD 7.3)

| Endpoint | Fungsi |
|---|---|
| `WS /ws/telemetry` | snapshot telemetri+RTK+checklist 10 Hz, event (statustext, upload_progress, log) |
| `POST /api/connect`, `/api/disconnect`, `GET /api/ports` | koneksi |
| `GET /api/params?refresh=&save=` | snapshot parameter drone |
| `POST /api/presets/diff` | diff profil vs drone |
| `POST /api/presets/upload` → `GET /api/presets/upload/{job}` | upload + verifikasi (progres via WS) |
| `POST /api/presets/save` | simpan nilai drone ke lapisan preset |
| `GET /api/history/{unit}`, `POST /api/history/{unit}/rollback` | riwayat & rollback |
| `POST /api/rtk/start|stop|survey|save-base|use-base`, `GET /api/rtk/status` | RTK |
| `POST /api/mission/upload|validate|template|files`, `GET /api/mission` | misi |
| `POST /api/action/token` lalu `/api/action/{arm,disarm,mode,takeoff,auto,drop,servo-test}` | aksi bertoken |
| `POST /api/action/rtl`, `/api/action/land` | satu klik, tanpa token |
| `GET /api/checklist`, `GET /api/logs/recent` | checklist, log sesi |

## 7. Pengujian

```powershell
.venv\Scripts\python -m pytest -q
```
```powershell
.venv\Scripts\python -m krti_gcs.presets.cli validate
```

109 tes: Preset Engine (merge, denylist, validator, diff < 2 s, writer, riwayat), uploader dengan drone palsu
(hijau 5× berturut-turut, kalibrasi tidak berubah, reboot, parameter baru, gagal → merah, armed → diblokir),
misi (template, validasi, drop, upload/download 10×), RTK (CRC, splitter, fragmentasi, survey-in),
checklist menolak arm untuk tiap syarat gagal, API end-to-end, dan **integrasi MAVLink sungguhan via UDP**
melawan `scripts/mini_sim.py` (termasuk restart GCS). CI (`.github/workflows/ci.yml`) menjalankan semuanya
di Windows & Linux + build UI.

## 8. Status fitur (ID PRD bagian 4)

| ID | Fitur | Status |
|---|---|---|
| K-01, K-02 | USB/UDP/TCP, auto-detect port & baud, indikator heartbeat | ✅ |
| P-01..P-07 | snapshot, preset berlapis, diff, denylist, upload+verifikasi, reboot terpandu, validasi rentang | ✅ |
| P-08, P-09 | riwayat & rollback, simpan ke preset | ✅ |
| P-10 | editor preset di UI | ⏳ (C) — edit YAML langsung |
| G-01..G-04 | telemetri, peta, aksi berpengaman, checklist | ✅ |
| R-01..R-03 | status RTK, relay RTCM, survey-in | ✅ (perlu uji dengan Here+ asli) |
| R-04 | simpan & pakai posisi base | ✅ (perlu uji hardware) |
| M-01..M-06 | misi di peta, upload/download, drop servo/gripper, drop manual + uji servo, template KRTI, file | ✅ |
| L-01 | log sesi | ✅ |
| L-02 | ekspor ke format log riset | ⏳ (C) |
| P-11, R-05, X-01 | wizard ukuran lain, NTRIP, kalibrasi in-app | ❌ (W, sesuai PRD) |

## 9. Yang BELUM diverifikasi (wajib sebelum dipakai terbang)

- **Belum dites dengan ArduPilot SITL maupun Cube Orange+/Here3/Here+ asli.** Semua jalur MAVLink baru
  dites dengan mini sim. Jalankan skenario di [docs/SITL.md](docs/SITL.md), lalu bench test (props dilepas).
- **Urutan drop di misi** (DO_SET_SERVO setelah NAV) harus dikonfirmasi di SITL (kriteria M-03).
- **Nilai di preset contoh hanya ilustrasi** (semua status `awal`). Ganti dengan `.param` hasil Fase 0.
- Survey-in & RTCM output memakai perintah UBX untuk u-blox M8P (Here+); cek dengan base asli.
- Ambang RTK/baterai adalah nilai awal — sesuaikan dari uji lapangan mini soccer.

## 10. Keputusan untuk pertanyaan terbuka PRD (bisa diubah)

| Pertanyaan | Keputusan sementara |
|---|---|
| Link telemetri | semua didukung (USB, UDP ESP32-C3, TCP) |
| Servo atau gripper | default servo `DO_SET_SERVO`; gripper via `gcs.drop.method: gripper` |
| Versi ArduCopter | 4.6.3 (metadata dibundel; versi lain via `scripts/build_param_metadata.py`) |
| Web atau desktop | web lokal di browser |
| Methodic Configurator | hanya referensi |
