# web/pvt/ — Sistem PVT (Psychomotor Vigilance Test)

Halaman tes PVT untuk mengukur kecepatan respons operator **sebelum dan sesudah shift** (DEC-27, ADR-0003). Dilayani di `/pvt/`, **terpisah** dari website peserta kuesioner (`/p/`) dan dashboard peneliti: punya rute API sendiri (`/api/pvt/*`) dan token perangkat sendiri.

## Masuk

**Perangkat bebas (DEC-28).** Buka `http://<IP-laptop>:8787/pvt/` di perangkat apa pun (tablet anggota peneliti, laptop, HP), lalu masukkan **kode PVT 6 karakter** yang tampil di dashboard peneliti (halaman **Kuisioner dan PVT** → kartu **Akses PVT**). Huruf kecil, spasi, atau tanda hubung tetap diterima. Server memberi perangkat itu token sendiri (disimpan di `localStorage`), jadi **banyak perangkat bisa dipakai bersamaan**. Bila peneliti **mengganti kode**, semua perangkat diminta memasukkan kode baru; hasil tes yang belum terkirim tetap aman di perangkat dan dikirim setelah masuk lagi.

## Halaman

| Hash | Halaman | Isi |
|---|---|---|
| `#/` | **Daftar shift** (halaman awal) | Shift terdaftar: belum dimulai/berjalan lebih dulu (jadwal terdekat), lalu yang selesai. Bila kosong: **"Belum ada shift yang terdaftar"**. Juga tombol **Simulasi PVT** |
| `#/shift/<shift_id>` | **ATC terdaftar** | Tombol per ATC bertuliskan **nama tampilan** (catatan subjek) dengan tanda sudah/belum PVT sebelum/sesudah. Shift belum dimulai: ATC yang sedang ada di tablet; shift berjalan/selesai: peserta sesi-sesi shift itu |
| `#/shift/<shift_id>/peserta/<subject_id>` | **Pengerjaan PVT** | **PVT sebelum shift dimulai** hanya aktif selama shift **belum dimulai**; **PVT sesudah shift selesai** hanya aktif setelah shift **diakhiri**; masing-masing sekali. Tombol nonaktif menampilkan alasannya → instruksi → tes → "Tes selesai dan tersimpan" |
| `#/simulasi` | **Simulasi** | Latihan singkat dengan protokol yang sama; ringkasan ditampilkan; **tidak disimpan** |

## File

| File | Fungsi |
|---|---|
| `index.html` | Kerangka halaman (kepala, `#main`) |
| `app.js` | Routing, pemanggilan API, halaman di atas, penyimpanan sementara hasil yang gagal terkirim (`localStorage`, dikirim ulang otomatis; idempoten per `pvt_run_id`) |
| `engine.js` | Mesin tes (`window.PVTEngine.run`): stimulus penghitung ms di kotak, ISI acak, respons sentuh/klik/Spasi/Enter, false start, timeout, batal. Juga `classify`/`summarize` untuk umpan balik |
| `styles.css` | Tampilan besar dan kontras tinggi; kotak respons tanpa seleksi teks/zoom ganda |

## Protokol (dari server, `GET /api/pvt/config`)

**PVT-B (Basner dkk. 2011): 3 menit, ISI acak 1–4 dtk termasuk 1 dtk tampilan RT, lapse ≥ 355 ms, false start < 100 ms atau tanpa stimulus, tidak merespons 30 dtk = lapse** (Basner, Mollicone & Dinges 2011, *Acta Astronautica* 69:949–959; DEC-29). Setelah RT ditampilkan 1 dtk, jeda acak berikutnya 0–3 dtk, sehingga jarak antar stimulus 1–4 dtk. Simulasi 30 dtk.

Metrik yang dihitung server dan diekspor: median/mean RT, **mean 1/RT** dan **slowest 10% 1/RT** (1/dtk), **fastest 10% RT**, lapses (termasuk tidak merespons), false starts, timeouts, dan **performance score** = 100% × (1 − (lapses + false starts) / (stimulus valid + false starts)). Tidak merespons dihitung dengan RT 30 dtk pada metrik RT; data trial mentah tetap dicatat "tidak merespons" (`rt_ms` kosong). Di MODE UJI dengan `PVT_TEST_DURATION_SECONDS` durasi bisa dipersingkat dan protokol diberi label `pvt-web-TEST`.

## Catatan pengukuran

- Waktu reaksi diukur di browser memakai clock monotonic; onset = timestamp frame `requestAnimationFrame` yang menampilkan stimulus, jadi RT dapat lebih besar ± satu frame (~16 ms pada 60 Hz). Latensi layar sentuh/perangkat tidak diukur.
- **Server menghitung ulang** klasifikasi trial dan ringkasan (`src/services/pvtWeb.js`); klasifikasi di sini hanya untuk umpan balik.
- **Bukan PVT-192.** Paper PVT-B memakai alat genggam PVT-192 (tombol fisik); ambang 355 ms ditentukan post hoc dan dapat bergantung pada perangkat. Versi browser/layar sentuh ini belum divalidasi setara: sebutkan sebagai keterbatasan di metode penelitian dan pakai perangkat yang sama untuk PRE dan POST bila memungkinkan.
- Hasil berstatus `UNVALIDATED`, tidak mendiagnosis, dan tidak menentukan kelayakan bertugas.

## Hubungan dengan folder lain

| Terhubung ke | Cara |
|---|---|
| `../shared/common.js` | `Q.h`, `Q.wib`, `Q.randomKey` |
| `../../src/app.js` | Rute `/api/pvt/config`, `/api/pvt/shifts`, `/api/pvt/shifts/:id/subjects`, `/api/pvt/shifts/:id/subjects/:subjectId`, `/api/pvt/results` (token perangkat dari `POST /api/pvt/session` dengan kode PVT) |
| `../../src/services/pvtWeb.js` | Protokol, daftar shift dan ATC terdaftar, aturan PRE (sebelum shift dimulai) / POST (setelah diakhiri), validasi, klasifikasi ulang, penyimpanan ke `pvt_results`/`pvt_trials` |
| `../researcher/` | Membuat/mengganti kode PVT (kartu Akses PVT); Monitoring dan halaman Shift menampilkan status PVT sebelum/sesudah |
| `../../scripts/ui-test.js` | Menguji halaman ini di Chrome headless (tes PRE dengan penekan otomatis dan simulasi) |
