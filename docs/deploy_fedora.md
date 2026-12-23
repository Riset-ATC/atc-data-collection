# Deploy di Fedora

Pemasangan dan update sistem di server `nuc-riset` (Fedora, SELinux Enforcing, firewalld).

Alur kerjanya:
- kode diubah di laptop, di-commit, lalu di-push ke `main`;
- di server cukup jalankan `deploy/update.sh`;
- kode tidak diedit langsung di server;
- tidak ada CI/CD dan Docker: layanan dijalankan systemd dengan versi yang dipin.

## 1. Susunan di server

| Lokasi | Isi | Pemilik |
|---|---|---|
| `/opt/atc-data-collection` | Clone repo, `server/.venv`, `web/dist`, `bin/mediamtx` | `admin` |
| `/var/lib/atc/data/atc.sqlite3` | Database | `atc` |
| `/var/lib/atc/recordings/` | Rekaman dan `manifest.json` | `atc` |
| `/var/lib/atc/backups/` | Cadangan database dari `update.sh` dan `reset-data.sh` | `atc` |
| `/var/lib/atc/camera-devices.env` | Kamera per meja yang dipilih di dashboard | `atc` |
| `/etc/atc/atc.env` | Environment produksi dan `ATC_SECRET_KEY` (640 `root:atc`) | root |
| `/etc/atc/cameras.env` | Mode kamera: format, ukuran, FPS, bitrate, audio | root |

| Layanan | Isi |
|---|---|
| `atc-api` | FastAPI di `127.0.0.1:8000` (1 worker) |
| `atc-mediamtx` | MediaMTX dan FFmpeg per kamera |
| `caddy` | `deploy/Caddyfile` dipasang ke `/etc/caddy/Caddyfile` |

Port:
- publik: 443/tcp (HTTPS), 80/tcp (tablet dan PVT), 8189/udp (live view);
- loopback saja: 8000, 8554, 8889, 9997;
- `/internal/*` tidak diteruskan Caddy.

| Untuk | Alamat |
|---|---|
| Dashboard admin | `https://<server>/admin` |
| Tablet | QR dari halaman Kuisioner dan PVT, lalu `http://<server>/p/` |
| PVT | `http://<server>/pvt/` dan kode PVT |

## 2. Pemasangan pertama

1. Pasang FFmpeg dari RPM Fusion, karena paket bawaan Fedora tidak punya `libx264`:
   ```
   sudo dnf install https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
   sudo dnf swap ffmpeg-free ffmpeg --allowerasing
   ffmpeg -encoders | grep libx264
   ```
2. Dari clone mana pun, sebagai `admin`:
   ```
   bash deploy/setup-server.sh
   ```
   Skrip ini idempoten. Isinya:
   - memasang paket;
   - membuat user `atc` beserta direktorinya;
   - membuat `/etc/atc/*.env` dengan secret acak;
   - meng-clone ke `/opt/atc-data-collection`;
   - menjalankan `update.sh`.
3. Buka firewall:
   ```
   sudo firewall-cmd --permanent --add-service=http --add-service=https --add-port=8189/udp
   sudo firewall-cmd --reload
   ```
4. Buat akun admin dashboard:
   ```
   sudo -u atc bash -c 'set -a; . /etc/atc/atc.env; cd /opt/atc-data-collection/server; .venv/bin/python -m app.cli set-admin-password'
   ```
5. Pasang root CA Caddy di laptop admin (§6).
6. Supaya mic kamera ikut terekam:
   ```
   sudo usermod -aG audio atc
   sudo systemctl restart atc-mediamtx
   ```

## 3. Update

Di server, sebagai `admin`:
```
/opt/atc-data-collection/deploy/update.sh
```

1. Menolak jalan bila ada shift yang merekam.
2. `git fetch` dan checkout `origin/main`.
3. `pip install`, unduh MediaMTX (SHA-256 dicek), `npm ci`, lalu build dashboard.
4. Hentikan layanan, cadangkan database ke `/var/lib/atc/backups/`, `alembic upgrade head`, lalu pasang unit systemd dan Caddyfile.
5. Nyalakan API (cek `/api/health`), MediaMTX, lalu Caddy.

Setelah update, cukup muat ulang halaman, karena Caddy dan FastAPI mengirim `Cache-Control: no-cache`.

Yang tidak ditangani `update.sh`:
- paket sistem baru (jalankan ulang `setup-server.sh`);
- variabel baru di `/etc/atc/atc.env` (bila tidak diisi, dipakai nilai bawaan; daftarnya di `deploy/atc.env.example`);
- rollback. Untuk kembali: hentikan layanan, salin cadangan database, lalu jalankan `update.sh --no-pull` di commit sebelumnya.

Jangan `dnf upgrade` selama periode pengambilan data. Upgrade di luar jadwal, lalu uji rekaman singkat.

Log:
```
journalctl -u atc-api -f
journalctl -u atc-mediamtx -f
journalctl -u caddy -f
```

## 4. Kamera

1. Pasang kamera ke port USB berlabel ("Meja 1 Wajah", "Meja 1 Atas", …).
   - Maksimal dua kamera per controller USB (cek `lsusb -t`).
   - Setelah semua kamera menyala, cek `dmesg` tidak ada error bandwidth USB.
2. Dashboard → **Rekaman**: pilih perangkat untuk tiap kamera, lalu **Simpan**.
   - Untuk kamera wajah, mikrofon bisa dipilih terpisah. *Otomatis* memakai mic yang menyatu dengan kamera USB. Kamera bawaan laptop tidak punya pasangan otomatis: pilih mic bawaannya di daftar.
   - FFmpeg kamera itu tersambung ulang dalam beberapa detik.
   - Pilihan terkunci selama shift merekam.
   - Satu kamera tidak bisa dipakai dua tempat.
3. Mode kamera ada di `/etc/atc/cameras.env`. Cek mode yang didukung dengan `v4l2-ctl -d <perangkat> --list-formats-ext`. Setelah mengubah, jalankan `sudo systemctl restart atc-mediamtx`.
4. Audio:
   - Meter mic di bawah live view (halaman Rekaman) bergerak bila mic terekam.
   - Tanpa grup `audio` atau tanpa mic, kamera merekam video saja. Alasannya tercatat di `journalctl -u atc-mediamtx`.
   - `ATC_CAM_AUDIO=off` mematikan audio.
   - **[Fakta 21/12] OBSBOT Tiny (USB `3564:fef0`)**: setelah dicolok, mic-nya mengirim sampel nol (−91 dB, meter tidak bergerak) walau terdeteksi, terbaca FFmpeg, volume maksimum, dan tidak di-mute. Suaranya masuk begitu volume kontrol "OBSBOT Tiny Microphone" ditulis ulang. `deploy/mic-volume.py` dipanggil `atc-camera.sh` setiap kamera mulai untuk menulis ulang volumenya (ID lain bisa ditambah lewat `ATC_MIC_REFRESH_USBIDS` di `/etc/atc/cameras.env`). `update.sh` juga memasang `deploy/wireplumber/50-atc-camera-mics.conf` agar PipeWire sesi desktop server tidak memegang mic OBSBOT (berlaku setelah reboot).
   - Cek level mic dari server (butuh FastAPI sehat, karena izin baca stream lewat FastAPI): `ffmpeg -rtsp_transport tcp -i rtsp://127.0.0.1:8554/meja2 -vn -t 5 -af volumedetect -f null - 2>&1 | grep _volume`. Sekitar −91 dB = sunyi total.5. Gimbal OBSBOT (24/12):
   - Kamera bergimbal (OBSBOT Tiny, Tiny 2 Lite) mendapat panel **Gimbal** di kartunya (halaman Rekaman), di bawah live view. Panel ini tidak muncul untuk webcam biasa.
   - **Atur gimbal** membuka konsolnya: panah atas/bawah/kiri/kanan (langkah 1°, 5°, atau 15°), tombol tengah (pan 0°, tilt 0°), dan zoom ±10.
   - **Simpan posisi ini** mencatat pan, tilt, dan zoom kamera itu di `/var/lib/atc/gimbal-presets.json`, beserta nama kameranya.
   - Setiap kali stream kamera tersedia (server menyala, kamera dicolok ulang, atau FFmpeg kamera dijalankan ulang), posisi tersimpan dipasang lagi 8 detik kemudian, setelah gimbal selesai kalibrasi sendiri. Posisi dipasang sekali lagi 12 detik setelahnya sebagai cadangan. Jedanya diatur dengan `ATC_GIMBAL_RESTORE_DELAY_S` dan `ATC_GIMBAL_RESTORE_RETRY_S`.
   - Pemulihan dilewati bila kamera di port itu bukan kamera yang posisinya disimpan (kabel tertukar). Panel lalu menampilkan peringatan dan event `gimbal_restore_failed` tercatat.
   - Selama shift merekam, konsol gerak terkunci agar sudut kamera tidak berubah tanpa sengaja. **Kembalikan ke posisi tersimpan** dan **Simpan posisi ini** tetap boleh dipakai.
   - Semua gerakan, penyimpanan, dan pemulihan tercatat sebagai event (`gimbal_*`) di log shift. Sudut kamera memengaruhi kalibrasi pelabelan mata, karena pose kepala diukur relatif terhadap kamera.
   - **AI tracking OBSBOT harus mati** (lewat OBSBOT Center). Bila hidup, kamera bergerak sendiri melawan posisi tersimpan.
   - Kontrolnya adalah kontrol UVC standar lewat `v4l2-ctl` (paket `v4l-utils`): pan dan tilt dalam detik busur (3600 = 1°), zoom 0–100. Cek manual: `v4l2-ctl -d <perangkat> -C pan_absolute,tilt_absolute,zoom_absolute`.
   - **[Fakta 24/12]** Tiny 2 Lite meja 1 bergeser saat `pan_absolute` diubah dari server sewaktu FFmpeg merekam, lalu kembali tepat ke posisi awal saat dikembalikan ke 0. Pan ±130° (langkah 1°), tilt ±90° (Tiny 2 Lite langkah 1°, OBSBOT Tiny langkah 2°).

## 5. Jam

- chronyd menjaga jam server. Semua timestamp memakai jam ini.
- RTC disetel ke UTC (`timedatectl set-local-rtc 0`). Tanpa internet di lokasi, jam setelah reboot bergantung pada RTC.

## 6. Root CA di laptop admin

Tablet dan HP tidak perlu CA, karena halaman tablet dan PVT memakai HTTP.

1. Salin CA dari server:
   ```
   sudo cat /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt > ~/atc-root-ca.crt
   ```
2. Di Windows, klik ganda berkasnya → *Install Certificate* → *Current User* → *Trusted Root Certification Authorities*.

Sertifikat untuk tiap alamat server (IP rumah, IP lokasi, Tailscale) dibuat CA yang sama, jadi CA cukup dipasang sekali.

`caddy validate` sebaiknya dijalankan sebagai user `caddy`. Bila dijalankan sebagai `admin`, ia membuat CA terpisah di `~/.local/share/caddy`.

## 7. Mengambil rekaman

- **Dari dashboard (21/12):** detail shift → **Unduh rekaman (ZIP)**. Isinya semua video shift (struktur `Sesi/Meja` dipertahankan), `manifest.json`, file lain di folder rekaman shift, dan ekspor Excel. ZIP tanpa kompresi dan dialirkan langsung (tanpa file sementara di server); tombolnya menampilkan perkiraan ukuran. Ditolak selama shift merekam. Unduhan ini tidak bisa dilanjutkan bila terputus, jadi untuk ukuran besar atau WiFi yang tidak stabil pakai `scp` di bawah.
- `admin` termasuk grup `atc`, jadi bisa membaca rekaman tanpa `sudo`.
- **Salin, jangan pindah:**
  ```
  scp -r admin@<server>:/var/lib/atc/recordings/<tanggal>_<label> .
  ```
- Merapikan ulang folder shift lama:
  ```
  sudo -u atc bash -c 'set -a; . /etc/atc/atc.env; cd /opt/atc-data-collection/server; .venv/bin/python -m app.cli organize-recordings'
  ```

## 7b. Unggah ke Google Drive (22/12)

Detail shift → kartu **Google Drive** → **Unggah ke Google Drive**: semua video shift (struktur `Sesi/Meja`), manifest, dan Excel diunggah ke folder Drive `ATC_DRIVE_FOLDER_ID`, di subfolder bernama folder rekaman shift. Upload berjalan di server (halaman boleh ditutup), satu upload pada satu waktu, dengan progres, kecepatan, dan sisa waktu. Upload yang terputus tinggal diulang; file yang sudah ada dan identik dilewati. Ditolak selama shift merekam. Mulai, selesai, gagal, dan batal tercatat sebagai event shift.

Menyiapkan (sekali; dikerjakan 22/12 untuk folder "Hasil Rekaman ATC"):

1. Di `/etc/atc/atc.env` isi `ATC_DRIVE_FOLDER_ID=<ID folder>` (bagian akhir link folder), lalu jalankan `update.sh`; skrip memasang `rclone` dan membuat `/var/lib/atc/rclone/`.
2. **Client ID Google sendiri.** Client ID bawaan rclone untuk Drive sedang dihentikan selama 2026, jadi buat sendiri di https://console.cloud.google.com dengan akun Google pemilik kuota (file yang diunggah memakai kuota akun ini):
   - buat project, lalu aktifkan **Google Drive API**;
   - **OAuth consent screen**: tipe *External*, lalu **Publish app** sampai berstatus *In production*. Bila dibiarkan *Testing*, Google mencabut token tiap 7 hari dan upload berhenti. Peringatan "belum diverifikasi" boleh dilewati karena aplikasi hanya dipakai tim sendiri;
   - **Credentials → OAuth client ID**, tipe *Desktop app*; catat Client ID dan Client secret.
3. **Login lewat terowongan SSH** (token tidak pernah keluar dari server). Dari laptop:
   ```
   ssh -L localhost:53682:localhost:53682 admin@<server>
   sudo -u atc rclone config --config /var/lib/atc/rclone/rclone.conf
   ```
   Buat remote baru bernama `atcdrive`, storage `drive`, isi client_id dan client_secret, scope `1` (drive), lalu jawab `y` untuk "Use web browser". Buka link `http://127.0.0.1:53682/auth?...` yang muncul di browser laptop, login, dan izinkan. Setelah "Got code", jawab Shared Drive `n`. Untuk login ulang tanpa membuat remote baru: `sudo -u atc rclone config reconnect atcdrive: --config /var/lib/atc/rclone/rclone.conf`.
4. Uji dan kunci berkasnya:
   ```
   sudo -u atc rclone lsf atcdrive: --drive-root-folder-id <ID folder> --config /var/lib/atc/rclone/rclone.conf
   sudo chmod 600 /var/lib/atc/rclone/rclone.conf
   ```
   Tidak perlu restart; kartu Drive di dashboard langsung siap.

**[Fakta 22/12]** Uji pertama dari dashboard: shift `2026-12-21_crash-test`, 8 file (129,9 MiB) terunggah dalam 43 detik, dan isi folder Drive sama persis dengan rencana.

Catatan:
- Berkas `rclone.conf` berisi token akses akun Google: jangan disalin ke repo atau dibagikan. Mencabut akses: hapus berkasnya, atau cabut di pengaturan keamanan akun Google (aplikasi pihak ketiga "rclone").
- Folder Drive cukup dibagikan ke akun yang dihubungkan; tidak perlu (dan sebaiknya tidak) dibuka untuk "siapa saja yang punya link".
- Upload memakai bandwidth internet lokasi; batasi dengan `ATC_DRIVE_BWLIMIT` (mis. `4M`) bila live view terganggu.
- Mengunggah rekaman wajah operator ke layanan cloud harus sesuai protokol etik penelitian dan izin pihak ATC.

## 8. Pelabelan mata (opsional)

Set `ATC_LABELING_ENABLED=true` di `/etc/atc/atc.env`, lalu jalankan `deploy/update.sh`. Detail, privasi, dan benchmark: [`pelabelan_mata.md`](pelabelan_mata.md).

## 8b. Log kondisi server (22/12)

`atc-condition-log.service` (dipasang `update.sh`, berjalan sebagai root dengan prioritas rendah dan tanpa akses jaringan) mencatat tiap 2 detik ke `/var/log/atc-kondisi-server.csv`: CPU (persen dan beban), frekuensi CPU, RAM, swap, sisa disk, status adaptor listrik, suhu CPU/GPU/NVMe, daya prosesor (APU), jumlah ffmpeg (kamera aktif), jumlah perangkat USB, dan status WiFi/LAN. Baris `BOOT` ditulis setiap server menyala, dan baris `USB` setiap perangkat dicolok atau dicabut (daftar lengkapnya di kolom `detail`). Setiap baris langsung disimpan ke disk, jadi baris terakhir sebelum listrik putus tidak hilang.

- Unduh dari dashboard: **Sistem → Log kondisi server** (24 jam terakhir, 7 hari, atau semua; CSV pemisah `;`).
- Di server: `grep -B5 ';BOOT;' /var/log/atc-kondisi-server.csv` menampilkan kondisi tepat sebelum setiap kali server menyala ulang.
- Berkas diputar ke `.1` setelah 100 MB (±2 minggu). Interval dan lokasi bisa diubah lewat `ATC_CONDITION_INTERVAL_S` dan `ATC_CONDITION_LOG` di `/etc/atc/atc.env`.
- Pencatat diagnosis manual 21/12 (`atc-power-watch`) dihapus oleh `update.sh`; lognya disimpan di `/var/log/atc-power-watch.log`.

## 9. Mengosongkan data uji

```
/opt/atc-data-collection/deploy/reset-data.sh
```

- **Dihapus:** semua shift, subjek, event, segmen, kuesioner, PVT, tautan tablet, dan semua file video.
- **Dipertahankan:** akun admin, daftar meja, pilihan kamera, `/etc/atc`, dan cadangan database lama.
- **Pengaman:**
  - menolak jalan saat ada shift merekam;
  - meminta konfirmasi dengan mengetik `HAPUS`;
  - membuat cadangan `…-pra-reset.sqlite3`.
- Video tidak bisa dikembalikan, jadi salin dulu bila masih perlu (§7).
- Setelah reset, buat ulang tautan tablet.
- Melihat isi database saja, tanpa menghapus: `python -m app.cli reset-data` (tanpa `--yes`).
