# web/researcher/ — Dashboard peneliti

Halaman kendali untuk peneliti, dilayani di `/researcher/`. Dipakai di laptop; bukan untuk peserta. Navbar atas (routing hash) berisi empat halaman; **Monitoring** adalah halaman utama.

## File

| File | Fungsi |
|---|---|
| `index.html` | Kerangka: kepala (judul, **navbar**, badge MODE UJI, status koneksi, jam, keluar), form masuk, dan satu `<main id="page">` yang diisi halaman aktif |
| `app.js` | Logika dashboard: login, routing (`#/monitoring`, `#/subjek`, `#/tablet`, `#/sesi`), polling tiap 2 detik, dan pembuat tiap halaman |
| `styles.css` | Tampilan (termasuk `[hidden] { display: none !important }` agar elemen tersembunyi tidak muncul sebelum login) |

## Halaman

| Navbar | Isi |
|---|---|
| **Monitoring** (utama) | Pilih sesi (default: yang ACTIVE, atau terbaru). Kepala sesi (Mulai/Akhiri, sisa waktu, shift "sesi ke-N dari M"), **satu panel per tablet** (peserta, baseline, jadwal, countdown, status tablet online/offline, PVT PRE/POST), impor PVT, ekspor JSON/CSV, rekaman video (tertaut + terdeteksi, tombol **Tautkan**), dan audit |
| **Peserta** | Buat `subject_id` (catatan non-PII opsional), daftar peserta (tablet tempat ia berada, jumlah sesi), tombol **Hapus** (nonaktif selagi di tablet atau punya sesi) |
| **Tablet** | **+ Tambah tablet** (jumlah bebas), tiap tablet: peserta yang ada atau pilihan peserta + **Tambahkan ke tablet** (**tautan tablet dibuat otomatis**, ditampilkan sekali), **Hapus peserta dari tablet**, **Buat ulang tautan**, **Hapus tablet**; **Tukar peserta antar tablet**; **Kosongkan semua tablet**; kartu **Akses PVT**: alamat `/pvt/`, **kode PVT** besar, jumlah perangkat masuk/online, **Buat/Ganti kode PVT** (DEC-28) |
| **Shift** | Peringatan bila ada tablet kosong, form **Buat shift** (label, jadwal mulai WIB, durasi tiap sesi; MODE UJI: interval dalam detik), kartu per shift: status (Terjadwal/Berjalan/Selesai), tanda lewat jadwal, tabel Sesi 1/Sesi 2 dengan **Pantau**, status PVT sebelum/sesudah per peserta, tombol **Mulai shift (sesi 1)**, **Mulai sesi 2**, **Akhiri shift**, **Hapus shift** (DEC-27) |

Alur: Peserta → Tablet (isi tiap tablet; kode PVT di kartu Akses PVT) → Shift (buat, Mulai shift; tukar peserta lalu Mulai sesi 2) → Monitoring. **Mulai** ditolak dengan pesan jelas bila ada tablet kosong.

## Perilaku penting

- **Masuk:** `RESEARCHER_API_KEY` disimpan di `sessionStorage` tab ini dan dikirim sebagai `Authorization: Bearer`.
- **Render ulang aman:** halaman tidak dirender ulang saat Anda sedang mengetik/memilih di sebuah form; isian form dipertahankan di memori.
- **Hapus permanen** (peserta, sesi) meminta mengetik ID; tablet dan pengosongan memakai konfirmasi biasa.
- Dashboard **tidak mengontrol perekaman video** dan tidak menjalankan tes PVT.

## Hubungan dengan folder lain

| Terhubung ke | Cara |
|---|---|
| `../shared/common.js` | `Q.h` (pembuat elemen), `Q.wib`, `Q.duration`, `Q.serverOffset`, `Q.slotLabel` (`TABLET-3` → "Tablet 3") |
| `../../src/app.js` | Rute peneliti `/api/...` (dilindungi kunci): `/api/tablets*`, `/api/subjects*`, `/api/sessions*`, `/api/pvt-results/import` |
| `../../src/services/tablets.js`, `sessions.js` | Logika tablet, Mulai sesi dari tablet, dan pengosongan di akhir shift |
| `../../src/services/reporting.js`, `recordings.js`, `pvt.js` | Data Monitoring, kandidat/tautan rekaman, impor PVT |
| `../../scripts/ui-test.js` | Menguji halaman-halaman ini di browser sungguhan |
