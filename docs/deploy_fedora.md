# Deploy di Fedora (C9)

Panduan memasang dan memperbarui sistem di server GEEKOM (`nuc-riset`). Melengkapi arsitektur §11 (jaringan & HTTPS) dan §17 (implementasi).

Label: **[Fakta]** dari pemeriksaan server/kode, **[Keputusan]** pemilik proyek, **[Usulan]** belum disetujui.

## 1. Kondisi server (dicek 21/11) **[Fakta]**

| Hal | Kondisi |
|---|---|
| OS | Fedora 44, kernel 7.1, SELinux **Enforcing**, firewalld aktif |
| Akses | SSH lewat Tailscale (`nuc-riset`, `100.94.202.60`), user `admin` (grup `wheel`) |
| Jaringan | WiFi `192.168.1.2` (kabel LAN tidak tersambung). Arsitektur §11 menyarankan kabel LAN di lokasi bila ada |
| Jam | chronyd aktif dan tersinkron, zona `Asia/Jakarta`. RTC diubah ke UTC oleh pemilik server (21/11) |
| Disk | ±241 GB kosong |
| Python / Node | 3.14 / 22 |
| FFmpeg | 8.1 dari **RPM Fusion** (21/11), dengan `libx264`, `h264_qsv`, `h264_vaapi` |

## 2. Keputusan 21/11 **[Keputusan]**

- **Langsung deploy ke Fedora.** Uji deploy di Windows tidak dilakukan.
- **Update manual, bukan CI/CD.** Kode diubah di laptop → commit → push → di server jalankan `deploy/update.sh`. Update otomatis berisiko me-restart layanan saat shift merekam, dan jaringan lokasi tidak bisa dijangkau GitHub. Akses server lewat SSH / VS Code Remote-SSH. Kode **tidak** diedit langsung di server.
- **Server mengikuti branch `main`** (keputusan 23/11). Sebelumnya `video-collection` (22/11). `video-collection` digabung ke `main` lewat PR #1 (`439306c`); pengembangan berikutnya langsung di `main`, dan `video-collection` disimpan sebagai arsip.
- **Tanpa Docker** (dikonfirmasi 22/11). Alasannya: kamera USB hotplug dan `/dev/v4l/by-path`, WebRTC UDP dengan IP asli, SELinux Enforcing, dan hanya satu server. Peran Docker digantikan oleh:
  - systemd (`enabled`, `Restart=always`);
  - sandbox systemd + user `atc`;
  - versi yang dipin (`requirements.txt`, `package-lock`, MediaMTX + SHA-256);
  - `setup-server.sh`/`update.sh`.

  Konsekuensinya, FFmpeg/Python/Caddy mengikuti paket Fedora. **[Usulan]** Jangan `dnf upgrade` di tengah periode pengambilan data. Upgrade di luar jadwal, lalu uji rekaman singkat.
- **FFmpeg dari RPM Fusion** (repo `rpmfusion-free` + `dnf swap ffmpeg-free ffmpeg`), agar pipeline `libx264` sama dengan yang diuji di dev. Encoder hardware Intel menjadi cadangan bila CPU berat (arsitektur §12).
- **Tablet & PVT lewat HTTP biasa (opsi A).** Tablet dan HP tidak perlu memasang root CA. Halaman tablet/PVT hanya memakai `fetch`, `localStorage`, dan `crypto.getRandomValues`, yang semuanya jalan tanpa HTTPS. Yang lewat HTTP hanya `/p/`, `/pvt/`, `/shared/`, `/api/participant/*`, `/api/pvt/*` (skor dengan ID pseudonim). Dashboard admin, login, API admin, dan live view tetap HTTPS saja (alamat lain di HTTP dialihkan ke HTTPS). Alasan pemilik proyek: jaringan lokal ATC, data pseudonim. Server dan tablet memakai WiFi ATC; *client isolation* WiFi ATC harus dicek di lokasi (arsitektur §11).
- **Alamat server tidak didaftarkan.** IP nuc-riset berbeda di tiap WiFi (rumah, ATC). Caddy melayani IP/nama apa pun yang dipakai untuk mengakses server; sertifikat HTTPS `tls internal` dibuat otomatis saat alamat itu pertama kali dipakai, setelah FastAPI mengizinkan namanya (`/internal/caddy/ask`, loopback). Di lokasi tidak ada yang perlu diubah.
- **[Usulan] IP tetap di WiFi ATC** (reservasi DHCP oleh IT ATC). Tablet menyimpan aksesnya per alamat (`localStorage`), jadi bila IP berubah, tablet harus memindai QR lagi.
- **Kamera dipilih dari dashboard** (Sistem → Kamera per meja). Server mendaftar kamera di `/dev/v4l/by-path`; yang dipilih hanya perangkatnya. Mode (±480p 16:9, 30 fps, bitrate) tetap di `/etc/atc/cameras.env`.
- **Aplikasi di `/opt/atc-data-collection`**, dijalankan user layanan `atc` (tanpa login, tanpa sudo). Data di `/var/lib/atc`, konfigurasi di `/etc/atc`. Folder `/home` tidak dipakai layanan (SELinux).

Efek samping yang tercatat: transaksi dnf saat memasang RPM Fusion membatalkan update offline yang sebelumnya dijadwalkan GNOME Software. Update sistem dijalankan manual (`sudo dnf upgrade`) di luar jadwal pengambilan data.

## 3. Susunan di server

| Lokasi | Isi | Pemilik |
|---|---|---|
| `/opt/atc-data-collection` | Clone repo (branch `main`, detached), `server/.venv`, `web/dist`, `bin/mediamtx` | `admin` (layanan hanya membaca) |
| `/var/lib/atc/data/atc.sqlite3` | Database | `atc` |
| `/var/lib/atc/recordings/<tanggal>_<label>/SesiN/MejaN/` | Rekaman fMP4 + `manifest.json` (dirapikan saat shift selesai; selama merekam di `<shift_id>/`) | `atc` |
| `/var/lib/atc/backups/` | Cadangan database otomatis dari `update.sh` (tidak dihapus otomatis) | `atc` |
| `/etc/atc/atc.env` | Environment produksi + `ATC_SECRET_KEY` (rahasia, 640 `root:atc`) | root |
| `/var/lib/atc/camera-devices.env` | Kamera per meja yang dipilih di dashboard | `atc` |
| `/etc/atc/cameras.env` | Mode kamera (format, ukuran, FPS, bitrate); perangkat bila diisi manual | root |

| Layanan systemd | Isi |
|---|---|
| `atc-api.service` | FastAPI di `127.0.0.1:8000` (1 worker: timer shift & scheduler kuesioner) |
| `atc-mediamtx.service` | MediaMTX + FFmpeg per meja (`deploy/atc-camera.sh`), rekaman di `/var/lib/atc/recordings` |
| `caddy.service` | Paket Fedora; konfigurasi `deploy/Caddyfile` → `/etc/caddy/Caddyfile` (bawaan Fedora dicadangkan sebagai `Caddyfile.fedora-orig`) |

Port **[Fakta, dari konfigurasi]**:
- Publik: **443/tcp** (HTTPS admin + semua), **80/tcp** (HTTP: tablet & PVT saja), dan **8189/udp** (media WebRTC live view).
- Loopback saja: 8000 (API), 8554 (RTSP), 8889 (signaling WebRTC), 9997 (Control API MediaMTX).
- `/internal/*` (hook MediaMTX) tidak diteruskan Caddy. FastAPI juga menolaknya bila ada header proxy.

Alamat yang dipakai:

| Untuk | Alamat |
|---|---|
| Dashboard admin | `https://<server>/admin` |
| Tablet KSS/SP-7 | QR / tautan dari halaman **Tablet & PVT** (`http://`), lalu `http://<server>/p/` |
| PVT | `http://<server>/pvt/` + kode dari halaman Tablet & PVT |

## 4. Pemasangan pertama

1. FFmpeg dari RPM Fusion (sudah dilakukan 21/11):
   ```
   sudo dnf install https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
   sudo dnf swap ffmpeg-free ffmpeg --allowerasing
   ffmpeg -encoders | grep libx264
   ```
2. Dari clone mana pun (mis. `~/atc-data-collection`), sebagai `admin`:
   ```
   bash deploy/setup-server.sh
   ```
   Skrip ini idempoten. Ia memasang paket (`caddy`, `v4l-utils`, …), membuat user `atc` dan direktori, membuat `/etc/atc/*.env` (secret dibuat acak dan tidak ditampilkan), meng-clone `/opt/atc-data-collection`, lalu menjalankan `deploy/update.sh`.

**Dijalankan pemilik server sendiri** (pengaturan keamanan sistem):

3. Firewall:
   ```
   sudo firewall-cmd --permanent --add-service=http --add-service=https --add-port=8189/udp
   sudo firewall-cmd --reload
   ```
4. Akun admin dashboard:
   ```
   sudo -u atc bash -c 'set -a; . /etc/atc/atc.env; cd /opt/atc-data-collection/server; .venv/bin/python -m app.cli set-admin-password'
   ```
5. Root CA Caddy dipasang di **laptop admin saja** (tablet/PVT lewat HTTP; PC ATC tidak disentuh), agar HTTPS dashboard tidak memunculkan peringatan. Berkasnya: `/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt` (milik user `caddy`). Salin dengan `sudo cat … > ~/atc-root-ca.crt`, lalu pasang di perangkat (§8).

### Hasil pemasangan 21/11 **[Fakta]**

- `setup-server.sh` + `update.sh` berhasil:
  - MediaMTX v1.21.3 terunduh (SHA-256 cocok);
  - dashboard ter-build;
  - migrasi `0001 → 0004`;
  - `atc-api`, `atc-mediamtx`, `caddy` aktif dan menyala otomatis saat boot.
- Uji HTTPS di server (`https://192.168.1.2`):
  - `/api/health` 200;
  - `/` → 302 `/admin`;
  - `/admin`, `/p/`, `/pvt/`, `/shared/*` 200;
  - **`/internal/*` 404**;
  - `/live/<meja>/whep` diteruskan ke MediaMTX.
- SELinux: Caddy berjalan sebagai `httpd_t`, API/MediaMTX sebagai `unconfined_service_t`. **Tidak ada penolakan AVC**, sehingga tidak perlu boolean/port SELinux tambahan.
- Saat itu situs masih per IP (`/etc/atc/caddy.env`). Sejak 21/11 malam diganti menjadi tanpa daftar IP. `update.sh` memasang `deploy/Caddyfile` sebagai `/etc/caddy/Caddyfile` (blok sambutan bawaan Fedora di port 80 ikut diganti) dan menghapus `caddy.env` serta drop-in lama.
- Tiga perbaikan saat pemasangan, sudah di-commit:
  - bit eksekusi skrip;
  - cek `libx264` yang gagal karena `grep -q` + `pipefail`;
  - `redir * /admin` di Caddyfile.
- Catatan: menjalankan `caddy validate` sebagai `admin` membuat CA terpisah di `~/.local/share/caddy`. Validasi sebaiknya dijalankan sebagai user `caddy`, atau CA sisa itu dihapus. Sisa dari 21/11 sudah dihapus.

## 5. Jam

- **[Fakta]** Semua timestamp (video, KSS/SP-7, PVT, event) memakai jam server. chronyd menjaga jam selama ada sumber waktu.
- RTC disetel ke UTC (server tidak dual-boot), dijalankan pemilik server 21/11 (`sudo timedatectl set-local-rtc 0`). Bila di lokasi tidak ada internet, jam sistem setelah reboot bergantung pada RTC.

## 6. Kamera

1. Tiap meja punya dua kamera (28/11): **wajah** (dengan mic) dan **atas** (menyorot mouse/keyboard, tanpa audio, opsional saat start shift). Pasang ke port USB yang diberi label "Meja 1 Wajah", "Meja 1 Atas", dst.
   - Bandwidth USB 2.0: maksimal **2 kamera per controller USB**. Di server ada dua controller (Bus 001 dan Bus 003, cek `lsusb -t`): mis. kamera Meja 1 di satu controller, kamera Meja 2 di controller lain. Setelah keempat kamera menyala, cek `dmesg` tidak ada error bandwidth USB dan FPS tetap 30.
2. Dashboard → **Sistem → Kamera per meja**: pilih kamera tiap baris ("Meja 1 · Wajah", "Meja 1 · Atas", …) dari daftar yang terdeteksi server (nama + port USB), lalu **Simpan**.
   - FFmpeg meja itu tersambung ulang dalam beberapa detik. Cek kecocokan meja lewat live view di Monitor.
   - Pilihan dikunci selama shift merekam. Satu kamera tidak bisa dipakai dua meja.
   - Kamera identik hanya bisa dibedakan dari **port USB**-nya, jadi label fisik port sangat penting.
3. Mode kamera (sekali, setelah verifikasi): cek `v4l2-ctl -d <perangkat> --list-formats-ext`, lalu sesuaikan `ATC_CAM_INPUT_FORMAT`, `ATC_CAM_CAPTURE_SIZE`, `ATC_CAM_OUTPUT_SIZE`, `ATC_CAM_FRAMERATE`, `ATC_CAM_BITRATE` di `/etc/atc/cameras.env`, lalu `sudo systemctl restart atc-mediamtx`.
4. Verifikasi wajib dari arsitektur §6: mode 16:9 720p (keputusan 28/11), dua kamera bersamaan tanpa error bandwidth USB, eksposur di ruang redup, dan AI tracking aktif.
5. **Suara (28/11):** mic bawaan kamera ikut terekam di file video yang sama (Opus). Sekali saja, dijalankan pemilik server:
   ```
   sudo usermod -aG audio atc
   sudo systemctl restart atc-mediamtx
   ```
   - Cek di **Sistem → Kamera per meja**: kolom stream menampilkan `H264 + Opus`. Di Monitor, bar level mic di bawah live view bergerak saat ada suara. Suara tidak diputar di browser, untuk mencegah gema masuk ke rekaman.
   - Kamera atas selalu tanpa audio.
   - Tanpa grup `audio` atau tanpa mic, kamera tetap merekam **video saja**. Alasannya tercatat di `journalctl -u atc-mediamtx` (`atc-camera: … rekam video saja`).
   - Mematikan suara: `ATC_CAM_AUDIO=off` di `/etc/atc/cameras.env`, lalu restart `atc-mediamtx`.
   - Kejernihan suara dicek dengan mendengarkan potongan rekaman (headphone, di luar ruang rekam).

## 7. Update rutin

Di laptop: commit → push ke `main`. Di server (SSH, sebagai `admin`):
```
/opt/atc-data-collection/deploy/update.sh
```
Urutannya:
1. **menolak jalan bila ada shift yang merekam** (`python -m app.cli recording-status`, exit 3);
2. `git fetch` + checkout `origin/main`;
3. `pip install`, MediaMTX (versi dipin, SHA-256), `npm ci` + build;
4. hentikan layanan, **cadangkan database** (`sqlite3 .backup` → `/var/lib/atc/backups/atc-<waktu>-<commit>.sqlite3`), `alembic upgrade head`, pasang unit systemd dan Caddyfile;
5. nyalakan API (cek `/api/health`), MediaMTX, lalu restart Caddy (menerapkan Caddyfile sepenuhnya).

Log layanan: `journalctl -u atc-api -f`, `journalctl -u atc-mediamtx -f`, `journalctl -u caddy -f`.

**Internet di lokasi [Keputusan 23/11]:** ATC punya internet, jadi `update.sh` dipakai apa adanya di lokasi. Bila internet bermasalah, server ditethering sementara ke paket data HP. Tidak disiapkan jalur update offline.

**Cache browser [Fakta]:** Caddy mengirim `Cache-Control: no-cache` untuk dashboard admin (kecuali `/assets/*` yang bernama hash) dan FastAPI melakukan hal yang sama untuk halaman tablet, sehingga setelah update cukup muat ulang halaman biasa.

**Tidak ditangani `update.sh`:**
- paket sistem baru (dipasang `setup-server.sh`);
- variabel baru di `/etc/atc/atc.env` (kode memakai nilai bawaan; daftar lengkap di `deploy/atc.env.example`);
- rollback otomatis. Untuk kembali: matikan layanan, salin cadangan database, lalu `update.sh --no-pull` di commit sebelumnya.

## 9. Mengambil rekaman

- `admin` sudah anggota grup `atc` (22/11), jadi bisa **membaca dan menyalin** rekaman tanpa `sudo`. Layanan tetap satu-satunya yang menulis.
- **Salin, jangan pindah.** Pada 22/11 satu segmen uji sempat dipindah ke home lalu masuk Trash. Segmen itu dikembalikan utuh, karena isinya tetap ada di Trash.
- Contoh dari laptop: `scp -r admin@<server>:/var/lib/atc/recordings/2026-11-22_SHIFT_1 .`
- Shift lama (sebelum penataan otomatis) dirapikan sekali dengan:
  ```
  sudo -u atc bash -c 'set -a; . /etc/atc/atc.env; cd /opt/atc-data-collection/server; .venv/bin/python -m app.cli organize-recordings'
  ```

## 10. Mengosongkan data uji coba (23/11)

Sebelum pengambilan data sungguhan, semua data uji dihapus dengan satu skrip (di server, sebagai `admin`):
```
/opt/atc-data-collection/deploy/reset-data.sh
```
- **Dihapus:** semua shift, subjek, event, segmen, kuesioner KSS/SP-7, PVT, tautan tablet, dan **semua file video** di folder rekaman.
- **Dipertahankan:** akun login admin, daftar meja, pilihan kamera, `/etc/atc`, dan cadangan database lama.
- **Pengaman:**
  - menolak jalan saat ada shift merekam;
  - menampilkan dulu isi yang akan dihapus, lalu meminta konfirmasi dengan mengetik `HAPUS`;
  - membuat cadangan database `…-pra-reset.sqlite3` di `/var/lib/atc/backups/`.
- **Video tidak bisa dikembalikan.** Salin dulu bila masih diperlukan (§9).
- Setelahnya, QR tablet lama tidak berlaku: tampilkan QR baru dari halaman Tablet & PVT.
- Hanya melihat isi database tanpa menghapus: `python -m app.cli reset-data` (tanpa `--yes`).

## 8. Memasang root CA di laptop admin

Hanya di laptop admin. Tablet dan HP untuk PVT tidak perlu (opsi A). PC ATC tidak disentuh. Tanpa CA, dashboard tetap bisa dibuka dengan menerima peringatan sertifikat.
- **Windows (laptop admin):** klik ganda `atc-root-ca.crt` → *Install Certificate* → *Current User* → *Trusted Root Certification Authorities*.
- Sertifikat untuk tiap alamat (IP rumah, IP ATC, Tailscale) dibuat otomatis oleh CA yang sama, jadi CA cukup dipasang sekali.
