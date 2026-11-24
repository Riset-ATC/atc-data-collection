# Rencana Implementasi Platform Video Collection

> **Rev. 2026-11-24 — sesi fleksibel.** Pergantian otomatis di menit 60 digantikan tombol **Ganti sesi** (jumlah sesi tidak dibatasi, batas shift 8 jam, migrasi `0005`). Teks C7 di bawah adalah rencana dengan model 19/11; perilaku yang berlaku ada di catatan revisi 24/11 dokumen arsitektur.

Dokumen ini memecah Fase 1 menjadi unit kecil untuk ditinjau, di-commit, dan di-push terpisah. Satu kode C = satu PR/commit reviewable. Setelah satu C siap, tunggu review sebelum lanjut.

## Cakupan

Pipeline video saja: kamera USB di server → FFmpeg → MediaMTX → rekaman lokal dan live view → sesi, event, segmen, manifest, status melalui FastAPI dan web admin. Target Fedora; pengembangan Windows memakai kamera virtual. MediaMTX v1.21.3. PC ATC tidak disentuh. WiFi putus boleh menghilangkan live view sementara, tetapi rekaman lokal harus berlanjut. **Model shift (rev. 2026-11-19):** 1 shift = 2 sesi × 60 menit. Peneliti memulai shift dari satu dashboard admin, dan kedua meja mulai merekam. Di menit 60 sesi 1 berakhir dan masa pergantian operator dimulai tanpa menghentikan rekaman; sesi 2 dimulai saat peneliti klik "Pergantian selesai" (atau otomatis setelah batas waktu). Rekaman berhenti otomatis 60 menit setelah sesi 2 dimulai, sehingga kedua sesi 60 menit penuh; stop manual tetap tersedia. FastAPI menjadi backend induk (satu DB, satu login). Halaman tablet (KSS/SP7) dan PVT diambil dari branch `test-questionnaire` tanpa mengubah tampilannya, lalu backend-nya dipindah ke FastAPI di branch ini (K1–K3). Audio di branch audio. Pembagian kerja ada di arsitektur §18.

## Aturan review agent

- Baca `docs/arsitektur_video_collection.md` dan kode terkait sebelum mengubahnya.
- Satu kode C per PR; deskripsikan tujuan, file, cara verifikasi, hasil, dan risiko.
- Jangan commit rahasia, `.env`, video, atau data riset. Jangan buat penghapusan otomatis rekaman.
- Perubahan skema memakai Alembic migration. Jangan mengubah desain jika hasil verifikasi berbeda dari asumsi; laporkan lebih dahulu.
- C berikutnya dimulai setelah review/persetujuan pemilik proyek.

- Mulai C3, setiap C yang menyentuh backend menyertakan **test otomatis (`pytest`)** dan semuanya harus lulus sebagai syarat review.

## Uji perangkat keras paralel — H0 (dikerjakan pemilik proyek, kapan saja sebelum C9)

Uji mandiri di Fedora dengan **dua Obsbot Tiny 2**, terpisah dari coding: checklist F1–F4 (format/resolusi/FPS yang tersedia, `/dev/v4l/by-path`, dua kamera bersamaan ±30 menit, mode 16:9 ~480p ≥ 20 FPS) dan F6 (AI tracking tanpa OBSBOT Center). Lebih cepat lebih baik: hasilnya menentukan perintah FFmpeg final di C9. Laporkan hasil (output `v4l2-ctl`, catatan FPS/error) sebelum C9 dimulai.

## Tahapan

### C1 — Kerangka repo dan dev
Struktur monorepo, FastAPI, React/Vite/TypeScript, `.env.example`, `.gitignore`, README awal, perintah run lokal.

**Review:** backend dan frontend berjalan dari instruksi README; tidak ada rahasia atau output build terlacak.

### C2 — MediaMTX dev dan kamera virtual
Konfigurasi MediaMTX v1.21.3, dua path meja, API hanya localhost, sumber FFmpeg `lavfi testsrc2`, WHEP.

**Spike wajib (dimajukan dari C7):** di MediaMTX v1.21.3, uji `PATCH /v3/config/paths/patch/{meja}` untuk `record` dan `recordPath` pada path yang sedang aktif. Apakah path atau FFmpeg di-restart? Berapa lama jedanya? Apakah segmen terpotong rapi? Apakah live view (WHEP) terputus? Catat hasilnya. Bila bermasalah, pakai alternatif di arsitektur §5 dan laporkan sebelum C6.

**Review:** dua live view tampil; path konsisten; Control API tidak terbuka ke LAN; rekaman tidak auto-delete; hasil spike PATCH terdokumentasi.

### C3 — Database, model, migrasi
Settings environment, SQLite WAL, SQLAlchemy 2, Alembic; model admin, peserta, meja, sesi, event, segmen.

**Review:** database bisa dibuat dari migrasi kosong; timestamp UTC; kode peserta tervalidasi; batas sesi aktif ditegakkan di backend; rekaman di luar DB; pytest lulus.

### C4 — Login admin dan CLI
Akun admin bersama, hash sandi, login/logout cookie HttpOnly, perlindungan endpoint admin, CLI mengatur sandi. Login ini menjadi satu-satunya login dashboard admin, menggantikan `RESEARCHER_API_KEY` branch kuesioner (arsitektur §18.2). Tambah test "migrasi Alembic hanya punya satu head" sebagai pengaman merge (§18.4).

**Status:** kode sudah ada di working tree, tetapi **ditahan** (belum di-commit) sampai integrasi dengan branch kuesioner disepakati.

**Review:** login salah ditolak; cookie/rahasia dikonfigurasi; route admin terlindungi; sandi tidak disimpan plaintext; pytest lulus.

### C5 — Subjek dan shift prepared (rev. 19/11)
Migrasi `0002` (arsitektur §8): `participants` → `subjects` (`SUB-XXXXXX`); `sessions` → `shifts` + `shift_assignments` (seq 1/2 per meja, seq 2 = kebalikan seq 1); `session_events` dan `recording_segments` terikat ke `shift_id` + meja; kolom jadwal PVT lama hilang. `0001` tidak diedit. Endpoint/UI membuat dan melihat subjek serta shift `prepared`. Endpoint event generik `POST /api/shifts/{id}/events` untuk modul lain.

Skema disusun agar tabel kuesioner (K1) bisa menempel lewat FK ke `subjects`/`shifts`/`stations`.

**Review:** validasi duplikasi dan bentrok di backend (subjek ganda dalam satu seq, shift ganda yang merekam); refresh/restart tidak menghilangkan data; aksi penting masuk event log; migrasi `0002` upgrade/downgrade lulus; pytest lulus.

### C6 — Integrasi MediaMTX dan hooks
Klien async `httpx2` (penerus `httpx`) ke Control API; status path; auth internal; hook available/unavailable, segment create/complete.

**Review:** tidak memblokir event loop; API hanya loopback; event hook divalidasi/idempotent dan dipetakan ke shift + meja dari path segmen; error terlihat jelas; pytest lulus.

### C7 — Lifecycle shift: rekam, tukar subjek, auto-stop (rev. 19/11)
State machine shift (arsitektur §17.5): cek stream kedua meja/disk, PATCH `record:true` kedua meja (`recordPath` di `<shift_id>/`), **akhir sesi 1 di menit 60 lalu masa pergantian operator (sesi 2 mulai saat peneliti klik "Pergantian selesai" atau otomatis setelah `ATC_HANDOVER_TIMEOUT_S`), tanpa PATCH**, auto-stop 60 menit setelah sesi 2 dimulai, stop manual, finalisasi, manifest per shift, **rekonsiliasi saat startup** (shift `recording`/`stopping` dicocokkan dengan MediaMTX + file di disk, timer tukar dan auto-stop dipasang ulang). Mode uji dengan durasi sesi dipercepat.

**Aturan wajib:** timer mulai dari rekaman terkonfirmasi aktif/segmen pertama, bukan klik. Timer berjalan server-side walau browser admin ditutup. Stop manual dan otomatis menggunakan finalisasi yang sama. Status `stopping` bertahan sampai segmen akhir kedua meja dan manifest selesai. Request berulang aman/idempotent.

**Review:** start ditolak bila prasyarat gagal; kegagalan PATCH di salah satu meja ditangani sesuai §17.5; shift uji 2 × 1 menit di kamera virtual menghasilkan rekaman menerus per meja tanpa jeda di menit 1, event `handover_started`, sesi 2 dimulai saat "Pergantian selesai" diklik atau batas waktu habis (`handover_completed`), dan auto-stop 1 menit setelah sesi 2 dimulai (kedua sesi sama panjang); stop manual menyimpan waktu aktual; `stop_reason` tercatat; restart FastAPI saat rekam memulihkan timer dan status; manifest mencantumkan penugasan/event/segmen; finalisasi gagal tidak dilaporkan sukses; pytest lulus.

### C8 — Dashboard admin
Login, subjek, shift, kepala shift (hitung mundur tukar & auto-stop), dua kartu meja (subjek saat ini), WHEP, status, durasi, segmen, event, ruang disk, start/stop shift. Fitur dashboard peneliti branch kuesioner (tablet, KSS/SP7, PVT, ekspor) dilebur bertahap setelah logikanya tersedia di FastAPI.

**Review:** state berasal dari server dan bertahan setelah refresh; tombol mengikuti prasyarat; stop meminta konfirmasi; live view reconnect tidak mengubah recording; tukar subjek di menit 60 tampak di kartu meja; kegagalan salah satu meja tampak jelas.

### K1 — Tablet dan kuesioner KSS/SP7 (port dari branch kuesioner)
Salin `web/participant` dan `web/shared` dari `origin/test-questionnaire` **tanpa mengubah tampilan**. Port ke FastAPI: tabel tablet/token/assessments/reminders/audit (migrasi Alembic, file model sendiri), token tablet terikat meja, scheduler KSS/SP7 (baseline per sesi, periodik 15 menit, reminder, tunda, `MISSED`/`INCOMPLETE`, masa tenggang), dan endpoint `/api/participant/...` (arsitektur §18.3). Bagi scheduler, tukar subjek di menit 60 = akhir sesi 1 sekaligus awal sesi 2. Tes Node dijadikan spesifikasi `pytest` (fake clock). Perilaku sisi tablet sama persis dengan branch kuesioner; yang disesuaikan hanya sambungan ke sisi admin (subjek/shift/tablet dari tabel video). Buat `docs/arsitektur_kuesioner.md` berisi aturan dan catatan penyesuaian sisi admin.

**Review:** checklist K1–K6 lulus di dev; tampilan dan perilaku tablet identik dengan branch kuesioner; penyesuaian sisi admin tercatat; pytest lulus.

### K2 — PVT (port dari branch kuesioner)
**[Keputusan 19/11]** PVT tidak ikut start shift, jadi **tidak disentuh sama sekali**: tampilan dan logikanya dipindah apa adanya. Yang disambungkan hanya sumber data shift & subjek (tabel video). Salin `web/pvt` tanpa mengubah tampilan. Port kode akses → token perangkat, validasi & perhitungan metrik PVT-B di server, PRE hanya sebelum shift dimulai dan POST hanya setelah shift selesai, satu hasil `COMPLETED` per shift + subjek + fase.

**Review:** checklist K7 lulus; pytest lulus.

### K3 — Dashboard: tablet, kuesioner, PVT, ekspor
Lebur fitur dashboard peneliti Node ke React admin: tautan tablet per meja, status KSS/SP7 per meja, kode akses PVT, status PVT PRE/POST, ekspor JSON/CSV per shift, audit.

**Review:** checklist K8 lulus; state berasal dari server dan bertahan setelah refresh.

Urutan yang disarankan: K1–K3 dikerjakan setelah C8 dan sebelum C9, karena membutuhkan skema shift (C5) dan lifecycle tukar subjek (C7).

### C9 — Deploy Fedora dan jaringan
Konfigurasi produksi v4l2/by-path, Caddy, systemd, firewall, chrony, environment dan direktori data.

**Review:** port publik hanya HTTPS dan UDP WebRTC; RTSP/API internal loopback; CA internal hanya dipasang di laptop admin/tablet tim, PC ATC tidak disentuh; data persisten, auto-delete mati, instruksi dependency `libx264` jelas.

### C10 — Inspeksi rekaman dan panduan operasi
`tools/check_recording.py`, README final, manifest, prosedur operator dan pemeriksaan dataset.

**Review:** alat melaporkan resolusi/FPS/durasi/frame/timestamp/gap/ukuran per segmen tanpa memodifikasi file asli; hasil pemeriksaan dapat ditinjau.

### C11 — Kandidat Fase 1
Integrasi kode, konfigurasi final, perbaikan temuan checklist, pencatatan versi dan persiapan uji lapangan.

**Review:** kriteria C1–C10 dan K1–K3 lulus; tidak ada blocker integritas/kehilangan data; kandidat siap diuji di Fedora. Kesiapan lapangan baru dinyatakan setelah checklist pengujian lulus.

## Tracking

Status yang disarankan: Belum mulai / Dikerjakan / Siap review / Lulus review / Terblokir.

| Kode | Status | PR/commit | Catatan |
|---|---|---|---|
| C1 | Lulus review | `525294a` | |
| C2 | Lulus review | `9afa3b9` | Spike PATCH: desain per sesi dipakai (arsitektur §5) |
| C3 | Lulus review | `c0dbe99` | |
| C4 | Siap review | `d577158` + perbaikan review | Docstring disesuaikan model tanpa login tablet; pembatas login tidak menumpuk entri IP; 72 tes lulus |
| C5 | Siap review | (belum di-commit) | Migrasi `0002`, API & UI subjek/shift, 130 tes lulus |
| C6 | Siap review | (belum di-commit) | Uji langsung dengan MediaMTX dev + kamera virtual; 164 tes lulus |
| C7 | Siap review | (belum di-commit) | Uji E2E 2×1 menit dengan MediaMTX dev lulus; race jadwal ditemukan & diperbaiki; masa pergantian (klik/otomatis) diuji E2E; 189 tes lulus |
| C8 | Siap review | (belum di-commit) | Monitor, Sistem, kontrol shift bersama; uji E2E kamera putus saat merekam; 195 tes lulus |
| K1 | Lulus review | `04f59dd` | Tablet KSS/SP-7 di FastAPI; halaman tablet identik; skenario tes branch kuesioner lulus; E2E lulus; 242 tes |
| K2 | Lulus review | `0c30589` | PVT-B di FastAPI (sistem terpisah, satu DB); halaman `web/pvt` identik; skenario `pvt-web.test.js` lulus; 254 tes; uji browser (Chrome, mode uji) lulus |
| K3 | Lulus review | `50bd6d1` + QR tautan tablet | Halaman Tablet & PVT, ringkasan KSS/SP-7 di kartu meja, kuesioner/PVT/ekspor JSON-CSV per shift; 260 tes; dicek user di browser. Tambahan 21/11: QR code tautan tablet (tautan tetap tampil di bawahnya) |
| C9 | Dikerjakan | `7929bec` … | Terpasang di nuc-riset (Fedora 44): layanan aktif, HTTPS + rute diuji, SELinux tanpa penolakan. Firewall, akun admin, RTC beres (21/11). Tablet/PVT lewat HTTP, Caddy tanpa daftar IP, kamera dipilih dari dashboard. Sisa: pasang & verifikasi kamera (`docs/deploy_fedora.md` §6) |
| C10 | Belum mulai | | |
| C11 | Belum mulai | | |

Audio, model ML, labeling, inferensi, dan dashboard prediksi berada di luar C1–C11 dan K1–K3. Pertahankan kontrak integrasi (arsitektur §18): `subject_id`, `shift_id`, penugasan meja per waktu, timestamp server, event endpoint, dan satu login admin. Branch `test-questionnaire` **tidak di-merge apa adanya** karena menghapus file video (§18.1). Merge `video-collection` ke `main` disarankan setelah C5 agar logika kuesioner dibangun di atas fondasi yang sama.
