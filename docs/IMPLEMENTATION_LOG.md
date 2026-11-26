# Log Implementasi

Catatan per sesi implementasi agar konteks tidak hilang antar angkatan / antar sesi kerja.
Tambahkan entri baru di ATAS setiap kali selesai mengimplementasikan sesuatu.

---

## 2026-11-26 — Sesi 1: implementasi awal seluruh fitur M + sebagian S

**Sumber**: PRD — KRTI GCS & Preset Manager (26 Nov 2026). Rencana: [PLANNING.md](PLANNING.md).

### Yang dibuat
| Fase | Hasil | File utama |
|---|---|---|
| A. Fondasi | pyproject, venv, metadata ArduCopter 4.6.3 (4.776 parameter) dari `apm.pdef.xml` resmi | `pyproject.toml`, `scripts/build_param_metadata.py`, `backend/krti_gcs/data/param_meta/` |
| B. Preset Engine | model Pydantic, store, merge berlapis (+ blok `gcs`), denylist, validator, diff + kategori, riwayat, writer (ruamel, komentar YAML terjaga), CLI | `backend/krti_gcs/presets/*`, `presets/**` |
| C. Koneksi | ConnectionManager (serial/UDP/TCP, auto-detect, heartbeat, reconnect, stream rate, param protocol, command ACK) | `connection/manager.py`, `ports.py`, `state.py`, `winudp.py` |
| D. Upload satu klik | Uploader sesuai PRD 5.5 (armed-block, snapshot, retry 3x, reboot, loop parameter baru maks 3 putaran, hijau/kuning/merah, laporan) + rollback | `presets/uploader.py` |
| E. Misi | template KRTI, validasi, builder (drop servo/gripper), protokol upload/download, file JSON/.waypoints | `mission/*` |
| F. RTK | splitter RTCM3/UBX + CRC24Q, fragmentasi GPS_RTCM_DATA, relay, survey-in/posisi tetap (UBX) | `rtk/*` |
| G. Keselamatan & log | checklist 7 item, token konfirmasi, log sesi JSONL | `safety/*`, `logs/session.py` |
| H. API | REST + WS + proxy tile | `api/*` |
| I. Frontend | tab Setup/Misi/Terbang, status bar, peta Leaflet, dialog konfirmasi ganda, slide-to-confirm | `frontend/src/**` |
| J. Dok & CI | README, panduan, SITL, CI GitHub Actions | `README.md`, `docs/*`, `.github/workflows/ci.yml` |
| Ekstra | mini simulator MAVLink untuk demo & uji integrasi tanpa hardware | `scripts/mini_sim.py`, `tests/test_integration_minisim.py` |

### Verifikasi yang sudah dilakukan
- `pytest`: **109 lulus** (unit + API + integrasi MAVLink UDP dengan mini sim).
- `krti-presets validate`: 5 lapisan, 1 profil, 58 parameter, 100% punya alasan+status, 0 error.
- `npm run build` sukses (TypeScript strict).
- Uji manual di browser dengan mini sim: diff (29 beda, 3 tidak dikenal, 4.6 ms) → upload → reboot otomatis →
  parameter notch yang baru muncul ikut terpasang → **HIJAU**; misi di peta → validasi → upload terverifikasi;
  tab Terbang menampilkan checklist & RTK.

### Bug yang ditemukan & diperbaiki saat pengujian
1. Merge blok `gcs`: nilai default lapisan atas menimpa nilai lapisan bawah → pakai `exclude_unset`.
2. Splitter RTCM membuang byte sync UBX yang terpotong di batas pembacaan serial.
3. `set_mode`: tabel `mavutil.mode_mapping_acm` ternyata {nomor: nama} → dibalik.
4. Proxy tile menyimpan tile "Access blocked" dari OSM (status 200 + header `x-blocked`) → kirim Referer + UA,
   tolak & jangan cache tile yang diblokir.
5. Windows UDP: ICMP port unreachable membuat socket macet setelah GCS/ESP32 restart → `SIO_UDP_CONNRESET`
   dimatikan via `WSAIoctl` (tes regresi ditambahkan).
6. pymavlink `udpout` di Windows mengikat port yang sama dengan tujuan (bentrok di satu laptop) → mini sim pakai port acak.

### Keputusan desain
- Keselamatan ditegakkan di backend (token sekali pakai, checklist dicek ulang saat arm, disarm-saat-terbang ditolak).
- Status `final` tidak bisa diberikan dari aplikasi (hanya lewat review Git).
- Parameter yang tidak dikenal drone setelah 3 putaran → MERAH (preset/firmware tidak cocok perlu diperhatikan).
- Tidak ada pengunduh tile massal (kebijakan OSM); cache dari browsing biasa.

### Belum / langkah berikutnya
1. Uji SITL sesuai tabel di [SITL.md](SITL.md) — terutama M-03 (urutan drop) dan P-05 (5× hijau).
2. Bench test Cube Orange+ + Here3 + ELRS + base Here+ (survey-in & relay RTCM nyata).
3. Isi preset dengan `.param` Fase 0 (ganti nilai ilustrasi).
4. Fitur C: P-10 editor preset di UI, L-02 ekspor log riset.
5. ~~Repo belum di-`git init`~~ → sudah (`main`, commit awal). Tinggal push manual ke GitHub tim agar CI berjalan.
   Catatan: `.gitignore` sempat berisi `logs/` yang ikut mengabaikan paket `backend/krti_gcs/logs/`;
   sekarang dipatok ke root (`/logs/`, `/tiles_cache/`) dan `*.tsbuildinfo` diabaikan.
