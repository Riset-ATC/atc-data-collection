# Uji coba lewat Tailscale

Mencoba sistem di server `nuc-riset` dari laptop. Server sudah berjalan otomatis, jadi di laptop cukup tersambung ke Tailscale dan membuka browser.

| Hal | Nilai |
|---|---|
| IP Tailscale | `100.94.202.60` |
| Dashboard admin | `https://100.94.202.60/admin` |
| Tablet | QR dari halaman Kuisioner dan PVT, lalu `http://<alamat>/p/` |
| PVT | `http://<alamat>/pvt/` dan kode PVT |

## 1. Sambungkan laptop

Server hanya terlihat dari tailnet pemilik server. Pilih salah satu:
- **Bergabung ke tailnet pemilik server:** minta undangan, lalu `tailscale login` dan `tailscale switch <akun>`.
- **Minta server dibagikan:** pemilik server memilih mesin `nuc-riset` → *Share*.

Cek sambungan:
```powershell
tailscale ping 100.94.202.60
```

## 2. Buka dashboard

1. Buka `https://100.94.202.60/admin`.
   - Peringatan sertifikat muncul karena Caddy memakai CA sendiri.
   - Terima peringatannya, atau pasang root CA ([`deploy_fedora.md`](deploy_fedora.md) §6).
2. Login dengan akun admin bersama.
3. Buka **Sistem** dan pastikan API, database, dan MediaMTX berstatus OK.

## 3. Alur uji

Ikuti alur kerja di [`README.md`](../README.md#alur-kerja):
1. Partisipan
2. Atur Shift
3. Tautan tablet dan kode PVT
4. PVT awal
5. Mulai shift
6. Ganti sesi
7. Hentikan
8. PVT akhir
9. Ekspor

Untuk uji cepat, set `ATC_TEST_MODE=true` di `/etc/atc/atc.env`, lalu restart `atc-api`.

## 4. Catatan

- Alamat di QR mengikuti alamat yang dipakai untuk membuka dashboard:
  - Dashboard dibuka lewat Tailscale: tablet juga harus memasang Tailscale.
  - Tablet di WiFi yang sama dengan server: buka dashboard lewat IP WiFi server sebelum membuat QR.
  - Alamat berubah: tablet harus memindai QR baru.
- Live view memakai UDP 8189. Bila video tidak muncul, cek sambungan UDP ke server.

## 5. SSH

```bash
ssh admin@100.94.202.60
```

| Keperluan | Perintah |
|---|---|
| Update aplikasi | `/opt/atc-data-collection/deploy/update.sh` |
| Log API / kamera / Caddy | `journalctl -u atc-api -f` · `atc-mediamtx` · `caddy` |
| Hapus semua data uji (termasuk video) | `/opt/atc-data-collection/deploy/reset-data.sh` |
