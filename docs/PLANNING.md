# Planning Implementasi — KRTI GCS & Preset Manager

Dokumen ini adalah rencana kerja yang diturunkan dari PRD (26 Nov 2026). Semua ID fitur
(K-xx, P-xx, G-xx, R-xx, M-xx, L-xx) mengikuti tabel di PRD bagian 4.

## 1. Asumsi & keputusan awal (menjawab "pertanyaan terbuka" PRD)

| Pertanyaan terbuka PRD | Keputusan sementara (bisa diubah) | Dampak ke kode |
|---|---|---|
| Link telemetri utama | Dukung semua: serial USB, UDP, TCP. Default USB. | `connection/` menerima string koneksi bebas (`COM5`, `udp:0.0.0.0:14550`, `tcp:192.168.4.1:5760`) |
| Drop pakai servo atau gripper | Default **servo** (`MAV_CMD_DO_SET_SERVO`), gripper tetap didukung via `drop.method: gripper` di lapisan Misi | `mission/builder.py` membangkitkan item sesuai metode |
| Versi ArduCopter | Dikunci **ArduCopter 4.6.3** (metadata dibundel). Versi lain bisa ditambah dengan skrip `scripts/build_param_metadata.py` | Validator membaca `backend/krti_gcs/data/param_meta/ArduCopter-<versi>.json` |
| UI desktop atau web | Web lokal di browser (backend menyajikan hasil build frontend) | Satu perintah `python -m krti_gcs` |
| Methodic Configurator | Hanya referensi, tidak dipakai ulang | — |

Asumsi lingkungan: tim kecil (≤ 10 orang), internal tool, anggaran Rp0, offline di lapangan,
Windows + Linux. Profil "internal-tool" → arsitektur monolit lokal sederhana (sesuai PRD bagian 7).

## 2. Target terukur (diturunkan dari PRD bagian 2 & 8)

| Target | Nilai | Cara cek |
|---|---|---|
| Diff + validasi preset | < 2 detik | unit test timing + log backend |
| Update telemetri ke UI | ≥ 5 Hz | WebSocket push 10 Hz |
| Parameter gagal tanpa ketahuan | 0 | read-back verifikasi + laporan |
| Parameter preset punya alasan + status | 100% | `scripts/validate_presets.py` di CI |
| Upload diblokir saat armed | selalu | unit test uploader |

## 3. Arsitektur

```
Browser (React + Vite + TS, Leaflet)
   │  REST + WebSocket (/ws/telemetry)
FastAPI backend (Python 3.11, satu proses)
   ├── connection/  pymavlink: reader thread, heartbeat, reconnect, stream rate, param & mission protocol
   ├── presets/     YAML + Pydantic: loader, merge berlapis, denylist, metadata, validator, diff, uploader, history
   ├── rtk/         pembaca RTCM3 (pyserial) → GPS_RTCM_DATA (fragmentasi 180 B) lewat connection/
   ├── mission/     model misi, template KRTI, validasi, upload/download, aksi drop
   ├── safety/      checklist pra-terbang, token konfirmasi aksi berbahaya
   ├── logs/        log sesi (JSONL) dan laporan upload
   └── api/         endpoint REST + WebSocket
Disk: presets/*.yaml (Git), history/<unit>/ (snapshot + laporan), logs/sessions/
```

Prinsip desain:
- **Logika murni terpisah dari I/O.** Merge/diff/validasi/builder misi = fungsi murni, mudah dites.
  Uploader & protokol misi bergantung pada antarmuka `Transport` sehingga bisa dites dengan drone palsu
  (`tests/fakes.py`) tanpa SITL.
- **Satu pemilik port drone.** Hanya `ConnectionManager` yang membuka port; RTK relay mengirim lewat dia.
- **Keselamatan di backend, bukan hanya di UI.** Arm/upload/disarm diperiksa di server.

## 4. Fase implementasi (urutan kerja di sesi ini)

| Fase | Isi | ID fitur | Gerbang selesai |
|---|---|---|---|
| A. Fondasi | Struktur repo, venv, pyproject, metadata parameter 4.6.3 | — | `pytest` jalan |
| B. Preset Engine | model YAML, loader, merge, denylist, metadata, validator, diff + kategori, history/snapshot, contoh preset & profil VTOL-01, validator CLI | P-02, P-03, P-04, P-07, P-08 | unit test hijau, validator preset hijau |
| C. Koneksi | ConnectionManager (serial/UDP/TCP, auto-detect, heartbeat, reconnect, stream rate), state telemetri | K-01, K-02, G-01 | tes parser state |
| D. Upload satu klik | uploader (PARAM_SET + read-back, retry 3x, reboot terpandu, loop parameter baru maks 3 putaran, laporan, snapshot sebelum/sesudah), "Simpan ke preset" | P-01, P-05, P-06, P-09 | tes dengan drone palsu |
| E. Misi & drop | model misi, template KRTI, validasi (geofence/ketinggian/jarak), upload/download + verifikasi, simpan/muat file, uji servo & drop manual | M-01..M-06 | tes builder + protokol palsu |
| F. RTK | parser RTCM3, fragmentasi GPS_RTCM_DATA, relay serial, statistik umur/throughput, survey-in (UBX CFG-TMODE3), simpan posisi base | R-01..R-04 | tes parser & fragmentasi |
| G. Keselamatan & log | checklist pra-terbang, token konfirmasi, log sesi JSONL | G-03, G-04, L-01 | tes checklist |
| H. API | REST + WebSocket sesuai PRD 7.3 | — | tes API (TestClient) |
| I. Frontend | tab Setup / Misi / Terbang, bar status, peta Leaflet + cache tile, diff, slide-to-confirm | G-02, UI | `npm run build` sukses |
| J. Dokumentasi & CI | README, panduan pemula, cara menambah preset, log implementasi, GitHub Actions | — | README lengkap |

Di luar lingkup versi ini (sesuai PRD): P-10 editor preset di UI (C), P-11, R-05, X-01 (W), L-02 (C).

## 5. Strategi uji
1. Unit test otomatis (CI): merge, denylist, validator, diff, YAML, RTCM, builder misi, checklist, uploader & protokol misi dengan drone palsu.
2. SITL: jalankan `sim_vehicle.py -v ArduCopter` lalu hubungkan GCS ke `udp:127.0.0.1:14550` (panduan di `docs/SITL.md`).
3. Bench & lapangan: mengikuti PRD bagian 10 (di luar sesi ini, dilakukan tim).

## 6. Risiko implementasi
- Uji SITL/hardware tidak bisa dilakukan di sesi ini → semua jalur I/O ditulis di atas antarmuka yang
  dites dengan drone palsu; uji SITL menjadi langkah pertama tim.
- Nilai di contoh preset hanya ilustrasi (status `awal`) — wajib diganti dengan `.param` hasil Fase 0.

---

## 7. Sesi 2 (2026-11-28) — P-10 editor preset & L-02 ekspor log riset

### P-10 Editor preset di UI (PRD 4, persona "Anggota Software: editor YAML")
| Bagian | Rencana |
|---|---|
| Backend `presets/editor.py` | `edit_params()` tambah/ubah/hapus parameter satu lapisan (ruamel, komentar terjaga) dan `replace_raw()` untuk mode Lanjutan (teks YAML penuh) |
| Aturan (sama dengan PRD 5.3 & 5.6) | denylist ditolak; status `final` tidak bisa diberikan; parameter yang sudah `final` tidak bisa diubah/dihapus dari aplikasi (hanya lewat review Git); `dites` wajib ID log; alasan wajib; lapisan divalidasi (`validate_layer`) **sebelum** ditulis → error = tidak ditulis |
| Tabrakan edit | setiap baca mengembalikan `hash` isi file; simpan dengan hash lama → 409 jika file sudah berubah (diedit orang lain / Git pull) |
| API | `GET /api/presets/layer/{nama}`, `PUT /api/presets/layer/{nama}`, `PUT /api/presets/layer/{nama}/raw` |
| UI | tab Setup → kartu "Editor preset": pilih lapisan → tabel parameter (edit inline, tambah, hapus) dengan info metadata (satuan, rentang, deskripsi); tab "YAML (Lanjutan)" |
| Di luar lingkup | membuat file lapisan/profil baru dari UI (tetap salin file, lihat MENAMBAH_PRESET.md); edit blok `gcs` lewat mode YAML saja |

### L-02 Ekspor ringkasan penerbangan ke format log riset (masalah / sebab / solusi / evaluasi)
| Bagian | Rencana |
|---|---|
| Perekam `logs/flight.py` | `FlightRecorder` 4 Hz: catat `flight_start`/`flight_end` (arm/disarm, termasuk arm dari RC), `telem` tiap 2 detik saat armed, `mode_change`, dan `drop_detected` (output servo drop berubah ke PWM buka — menangkap drop AUTO dari misi, bukan hanya drop manual) |
| Ringkasan `logs/export.py` | baca JSONL sesi → per penerbangan: durasi, ketinggian & kecepatan maks, baterai awal/akhir/min, arus maks, distribusi status RTK, satelit min, urutan mode, daftar drop (waktu, posisi, ketinggian, RTK), pesan peringatan; plus aktivitas GCS (upload preset, misi, override) |
| Temuan otomatis | link hilang, baterai di bawah ambang, drop tanpa RTK Fixed, arm override, disarm darurat, upload tidak hijau, misi tidak terverifikasi → disarankan sebagai isi "Masalah" (tetap diisi/diperiksa manusia) |
| Format | Markdown: judul `LR-YYYY-MM-DD`, tabel identitas, bagian Masalah/Sebab/Solusi/Evaluasi, lalu lampiran data otomatis |
| API | `GET /api/logs/summary?file=`, `POST /api/logs/export` → markdown |
| UI | tab Terbang → kartu "Log riset": pilih sesi → ringkasan → isi 4 bagian → unduh `.md` / salin |

### Uji
Unit test editor (aturan final/denylist/hash/komentar terjaga), recorder (transisi arm, drop servo), ringkasan & markdown,
tes API, lalu uji manual di browser dengan mini sim (terbang + drop AUTO → ekspor).
