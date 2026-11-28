# Uji tanpa hardware: mini sim & ArduPilot SITL

PRD bagian 10: setiap fitur diuji bertingkat — **simulator → meja (props dilepas) → lapangan**.

## 1. Mini sim (paling cepat, sudah ada di repo)

`scripts/mini_sim.py` meniru protokol MAVLink yang dipakai GCS: heartbeat, telemetri dasar,
parameter (termasuk parameter notch yang baru muncul setelah `INS_HNTCH_ENABLE=1` + reboot),
arm/mode/servo, misi, dan GPS_RTCM_DATA. Cocok untuk demo UI dan latihan anggota baru.

```powershell
.venv\Scripts\python scripts\mini_sim.py
```
```powershell
.venv\Scripts\python -m krti_gcs --connect udp:0.0.0.0:14550
```

**Bukan** pengganti SITL: tidak ada fisika terbang, EKF, failsafe, atau eksekusi misi sungguhan.

## 2. ArduPilot SITL (wajib sebelum uji meja)

Paling mudah di WSL2 (Ubuntu) atau Linux:

```bash
git clone --recurse-submodules https://github.com/ArduPilot/ardupilot.git
cd ardupilot && git checkout Copter-4.6.3 && git submodule update --init --recursive
Tools/environment_install/install-prereqs-ubuntu.sh -y && . ~/.profile
cd ArduCopter && sim_vehicle.py -v ArduCopter -f quad --console --map --out=udp:<IP-laptop-Windows>:14550
```

Lalu di GCS hubungkan ke `udp:0.0.0.0:14550`.

### Skenario uji SITL yang harus lulus (kriteria penerimaan PRD 10)

| ID | Langkah | Lulus jika |
|---|---|---|
| P-05 | Tab Setup → Bandingkan → Upload profil VTOL-01, ulangi 5 kali (reset SITL dengan `-w` di antaranya) | 5× hasil HIJAU berturut-turut |
| P-04 | Catat `COMPASS_OFS_*`, `INS_ACCOFFS_*` sebelum upload | nilainya sama persis sesudah upload |
| P-06 | Upload dengan `FRAME_CLASS`/`CAN_*` berubah | reboot otomatis, terverifikasi tanpa langkah manual |
| M-02 | Upload misi template KRTI 10 kali | 10× "terverifikasi" |
| M-03 | Jalankan misi AUTO di SITL, amati `SERVO9` di console (`servo9`) | servo membuka di titik drop SETELAH hover, lalu menutup |
| G-04 | Cabut GPS (`param set SIM_GPS1_ENABLE 0`), ubah 1 parameter, turunkan baterai (`param set SIM_BATT_VOLTAGE 13`) | tombol ARM ditolak untuk tiap kasus |
| G-03 | Coba disarm saat terbang | ditolak; RTL selalu bisa 1 klik |
| L-02 | Setelah misi AUTO + drop, buka Terbang → Log riset | 1 penerbangan, drop otomatis tercatat dengan posisi & status RTK |

Catat hasil di log riset (format masalah / sebab / solusi / evaluasi) — gunakan kartu **Log riset** di tab Terbang.

> Catatan M-03: urutan perintah DO di ArduPilot dijalankan saat NAV sebelumnya *dimulai*.
> Builder misi sudah memperhitungkan ini (lihat `backend/krti_gcs/mission/builder.py`), tetapi
> perilakunya **wajib** dikonfirmasi di SITL sebelum dipakai terbang.
