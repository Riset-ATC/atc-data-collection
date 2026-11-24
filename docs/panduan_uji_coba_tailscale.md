# Panduan uji coba lewat Tailscale

Langkah mencoba sistem yang sudah terpasang di server `nuc-riset` dari laptop, lewat Tailscale. Server sudah berjalan otomatis (systemd, lihat [`deploy_fedora.md`](deploy_fedora.md)), jadi **tidak ada yang perlu dijalankan di laptop**: cukup tersambung ke server lalu membuka dashboard di browser.

| Hal | Nilai |
|---|---|
| Server | `nuc-riset` (Fedora) |
| IP Tailscale | `100.94.202.60` |
| Dashboard admin | `https://100.94.202.60/admin` |
| Tablet KSS/SP-7 | QR dari halaman **Tablet & PVT**, lalu `http://<alamat>/p/` |
| PVT | `http://<alamat>/pvt/` + kode PVT |

## 1. Sambungkan laptop ke tailnet server

Server hanya terlihat dari tailnet pemilik server. Bila laptop masih masuk ke tailnet akun sendiri, `100.94.202.60` tidak bisa dijangkau. Pilih salah satu cara:

- **A. Bergabung ke tailnet pemilik server.**
  1. Minta pemilik server mengundang akun Anda (admin console Tailscale → *Users* → *Invite*).
  2. Di laptop, klik ikon Tailscale di tray → *Account* → *Add account*, lalu login. Atau dari terminal:
     ```powershell
     tailscale login
     tailscale switch <akun>
     ```
  3. Selama masuk ke tailnet itu, perangkat di tailnet Anda sendiri tidak terlihat. Pindah kembali dengan `tailscale switch`.
- **B. Minta server dibagikan ke akun Anda.** Pemilik server memilih mesin `nuc-riset` → *Share*. Server akan muncul di tailnet Anda tanpa perlu berpindah akun.

Cek sambungan:

```powershell
tailscale status
tailscale ping 100.94.202.60
```

## 2. Buka dashboard admin

1. Buka **https://100.94.202.60/admin**.
2. Akan muncul peringatan sertifikat, karena sertifikatnya dibuat sendiri oleh Caddy (`tls internal`). Terima peringatannya, atau pasang root CA Caddy di laptop supaya peringatan hilang ([`deploy_fedora.md`](deploy_fedora.md) §8).
3. Login dengan akun admin bersama. Username dan sandinya minta ke pemilik server; tidak disimpan di repo.
4. Buka halaman **Sistem** dan pastikan API, database, MediaMTX, dan kamera per meja berstatus OK.

## 3. Alur uji coba

1. **Subjek:** buat `subject_id`. Catatan subjek dipakai sebagai nama tampilan di PVT.
2. **Shift:** buat shift dan pilih subjek untuk Meja 1 dan Meja 2.
3. **Tablet & PVT → Buat tautan** untuk tiap meja, lalu pindai QR-nya dengan tablet. QR dan tautannya hanya tampil sekali. Setelah itu tablet cukup membuka `http://<alamat>/p/`.
4. **PVT sebelum shift:**
   1. Di kartu **Akses PVT**, klik **Buat kode PVT**.
   2. Buka `http://<alamat>/pvt/` di perangkat apa pun dan masukkan kode 6 karakter tadi.
   3. Pilih shift → ATC → **PVT sebelum shift**. Hanya bisa selama shift belum dimulai.
5. **Mulai shift:** rekaman kedua meja berjalan, dan baseline KSS + SP-7 muncul di tablet. Sesudah itu kuesioner periodik muncul tiap 15 menit sejak baseline disimpan.
6. **Pergantian:**
   1. Di menit ke-60, sesi 1 berakhir.
   2. Tekan **Pergantian selesai** setelah operator bertukar meja. Bila tidak ditekan, sesi 2 dimulai otomatis setelah 120 detik.
   3. Sesi 2 berhenti sendiri 60 menit kemudian.
7. **PVT sesudah shift:** hanya bisa setelah shift selesai.
8. **Ekspor:** Shift → detail → **Ekspor** (JSON lengkap atau CSV per tabel).

## 4. Hal yang perlu diperhatikan

- **Tablet dan HP juga harus bisa menjangkau server.** Alamat di QR mengikuti alamat yang dipakai untuk membuka dashboard (`web/src/lib/urls.ts`).
  - Dashboard dibuka lewat `100.94.202.60`: tablet harus memasang Tailscale dan masuk ke tailnet yang sama.
  - Tablet memakai WiFi yang sama dengan server: buka dashboard lewat IP WiFi server sebelum membuat QR.
  - Tablet menyimpan aksesnya per alamat, jadi bila alamat berubah, tablet harus memindai QR baru.
- **Uji cepat** (durasi sesi singkat, interval kuesioner dan PVT dipercepat) butuh `ATC_TEST_MODE=true` di `/etc/atc/atc.env` di server. Ini perubahan di server, jadi minta izin pemilik server dulu. Rinciannya ada di [`../README.md`](../README.md) §4b–4c.
- **Live view** memakai UDP 8189. Konfigurasi MediaMTX (`webrtcIPsFromInterfaces: yes`) mencakup antarmuka Tailscale. Bila video live tidak muncul, cek sambungan UDP ke server.

## 5. Akses SSH (bila diberi izin)

```bash
ssh admin@100.94.202.60
```

| Keperluan | Perintah di server |
|---|---|
| Update aplikasi (menolak jalan saat shift merekam) | `/opt/atc-data-collection/deploy/update.sh` |
| Log API | `journalctl -u atc-api -f` |
| Log kamera/MediaMTX | `journalctl -u atc-mediamtx -f` |
| Log Caddy | `journalctl -u caddy -f` |
| Hapus semua data uji (termasuk **semua video**, konfirmasi ketik `HAPUS`) | `/opt/atc-data-collection/deploy/reset-data.sh` |

Kode **tidak** diedit langsung di server: ubah di laptop → commit → push ke `main` → jalankan `update.sh` di server ([`deploy_fedora.md`](deploy_fedora.md) §2, §7).
