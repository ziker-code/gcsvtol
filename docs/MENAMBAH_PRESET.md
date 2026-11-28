# Cara menambah / mengubah preset

Preset adalah file YAML di `presets/`, satu file per lapisan, dan **dikelola lewat Git**.

Mengubah parameter lapisan yang sudah ada bisa langsung dari aplikasi: tab **Setup → 5. Editor preset**
(tabel, atau mode YAML untuk blok `gcs`). Aturan di bawah tetap berlaku dan dicek sebelum file ditulis.
Setelah menyimpan, tetap `git commit` agar perubahan direview.

```
presets/
  base/       lapisan 1 - sama untuk semua drone (failsafe, mode, fence, logging)
  frame/      lapisan 2 - kelas drone (FRAME_*, filter, notch, PID awal)
  hardware/   lapisan 3 - komponen (CAN Here3, ELRS, baterai, SERVOx_FUNCTION motor)
  mission/    lapisan 4 - tugas (servo drop, WPNAV_SPEED, RTL_ALT) + blok gcs.drop
  units/      lapisan 5 - satu drone (SYSID, PID hasil tuning unit itu)
  profiles/   daftar lapisan per drone
  denylist.yaml
```

## Format satu parameter

```yaml
  ATC_RAT_RLL_P:
    value: 0.08
    status: awal          # awal | dites | final
    alasan: titik awal, belum dites di AUW 1 kg     # WAJIB
    log: LR-2027-01-12    # WAJIB jika status dites/final
    reboot: true          # opsional; default diambil dari metadata ArduPilot
```

Aturan status (PRD 5.6):

| Status | Arti | Siapa yang boleh mengubah |
|---|---|---|
| awal | titik awal dari referensi, belum dites | siapa saja |
| dites | sudah terbang & tercatat di log riset | anggota Software / Elektrikal |
| final | dipakai di gladi/lomba | ketua riset, lewat review Git (tidak bisa dari aplikasi) |

## Blok `gcs` (pengaturan sisi GCS, ikut digabung berlapis)

```yaml
gcs:
  min_battery_v: 15.2      # ambang checklist pra-terbang
  require_rtk: true        # checklist minta RTK Fixed
  drop:                    # konfigurasi drop P3K (biasanya di lapisan mission)
    method: servo          # servo | gripper
    servo_channel: 9
    pwm_open: 1900
    pwm_close: 1100
    hover_before_s: 2
    hold_open_s: 2
  mission:                 # batas validasi misi
    min_alt_m: 3
    max_alt_m: 40
    max_leg_m: 300
    fence_radius_m: 150
    default_alt_m: 10
    default_speed_ms: 3
```

## Langkah membuat drone/profil baru

1. Salin `presets/units/unit-vtol-01.yaml` → `unit-vtol-02.yaml`, ganti `layer:` dan `SYSID_THISMAV`.
2. Salin `presets/profiles/VTOL-01.yaml` → `VTOL-02.yaml`, ganti `profile`, `unit`, dan lapisan terakhir.
3. Validasi:
   ```powershell
   .venv\Scripts\python -m krti_gcs.presets.cli validate
   ```
   ```powershell
   .venv\Scripts\python -m krti_gcs.presets.cli merged VTOL-02
   ```
4. Commit & buat pull request; CI menjalankan validator otomatis.

## Dari `.param` Mission Planner ke preset (Fase 0)

Setelah drone terbang stabil dengan Mission Planner, simpan `.param`. Bandingkan dengan preset:

```powershell
.venv\Scripts\python -m krti_gcs.presets.cli diff VTOL-01 drone-stabil.param
```

Pindahkan nilai yang relevan ke lapisan yang tepat dengan status `dites` + ID log riset.
Jangan pernah memasukkan parameter kalibrasi (denylist menolaknya).

## Versi firmware lain

Metadata dibundel untuk ArduCopter 4.6.3. Untuk versi lain:

```powershell
.venv\Scripts\python scripts\build_param_metadata.py --version 4.6.2
```
