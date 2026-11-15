# Rencana Implementasi Platform Video Collection

Dokumen ini memecah Fase 1 menjadi unit kecil untuk ditinjau, di-commit, dan di-push terpisah. Satu kode C = satu PR/commit reviewable. Setelah satu C siap, tunggu review sebelum lanjut.

## Cakupan

Pipeline video saja: kamera USB di server → FFmpeg → MediaMTX → rekaman lokal dan live view → sesi, event, segmen, manifest, status melalui FastAPI dan web admin. Target Fedora; pengembangan Windows memakai kamera virtual. MediaMTX v1.21.3. PC ATC tidak disentuh. WiFi putus boleh menghilangkan live view sementara, tetapi rekaman lokal harus berlanjut. Peneliti memulai sesi; server otomatis menghentikan rekaman setelah 2 jam sejak rekaman terbukti aktif; stop manual tetap tersedia. KSS web/tablet, PVT, dan audio bukan deliverable Fase 1.

## Aturan review agent

- Baca `docs/arsitektur_video_collection.md` dan kode terkait sebelum mengubahnya.
- Satu kode C per PR; deskripsikan tujuan, file, cara verifikasi, hasil, dan risiko.
- Jangan commit rahasia, `.env`, video, atau data riset. Jangan buat penghapusan otomatis rekaman.
- Perubahan skema memakai Alembic migration. Jangan mengubah desain jika hasil verifikasi berbeda dari asumsi; laporkan lebih dahulu.
- C berikutnya dimulai setelah review/persetujuan pemilik proyek.

- Mulai C3, setiap C yang menyentuh backend menyertakan **test otomatis (`pytest`)** dan semuanya harus lulus sebagai syarat review.

## Prasyarat sebelum C1 (diurus pemilik proyek)

- Commit awal berisi `docs/`, repo remote, dan aturan branch (`main` + branch per C; `feature/audio` untuk modul audio).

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
Akun admin bersama, hash sandi, login/logout cookie HttpOnly, perlindungan endpoint admin, CLI mengatur sandi.

**Review:** login salah ditolak; cookie/rahasia dikonfigurasi; route admin terlindungi; sandi tidak disimpan plaintext; pytest lulus.

### C5 — Peserta dan sesi prepared
Endpoint/UI membuat dan melihat peserta serta sesi `prepared`, terikat ke meja.

**Review:** validasi duplikasi dan bentrok di backend; refresh/restart tidak menghilangkan data; aksi penting masuk event log; pytest lulus.

### C6 — Integrasi MediaMTX dan hooks
Klien async `httpx` ke Control API; status path; auth internal; hook available/unavailable, segment create/complete.

**Review:** tidak memblokir event loop; API hanya loopback; event hook divalidasi/idempotent dan dipetakan ke sesi dari path segmen; error terlihat jelas; pytest lulus.

### C7 — Lifecycle rekaman dan auto-stop
State machine, cek stream/disk, PATCH recording, finalisasi, manifest, stop manual, auto-stop durasi target (default 2 jam, per sesi), **rekonsiliasi saat startup** (sesi `recording`/`stopping` dicocokkan dengan MediaMTX + file di disk, timer auto-stop dipasang ulang) — arsitektur §17.5.

**Aturan wajib:** timer mulai dari rekaman terkonfirmasi aktif/segmen pertama, bukan klik. Timer berjalan server-side walau browser admin ditutup. Stop manual dan otomatis menggunakan finalisasi yang sama. Status `stopping` bertahan sampai segmen akhir dan manifest selesai. Request berulang aman/idempotent.

**Review:** start ditolak bila prasyarat gagal; stop manual menyimpan waktu aktual; auto-stop teruji (timer dipercepat); `stop_reason` tercatat; restart FastAPI saat rekam memulihkan timer dan status; implementasi mengikuti hasil spike PATCH dari C2; manifest mencantumkan sesi/event/segmen; finalisasi gagal tidak dilaporkan sukses; pytest lulus.

### C8 — Web admin
Login, peserta/sesi, dua kartu meja, WHEP, status, durasi, segmen, event, ruang disk, start/stop satu atau dua meja.

**Review:** state berasal dari server dan bertahan setelah refresh; tombol mengikuti prasyarat; stop meminta konfirmasi; live view reconnect tidak mengubah recording; kegagalan parsial “mulai keduanya” tampak jelas.

### C9 — Deploy Fedora dan jaringan
Konfigurasi produksi v4l2/by-path, Caddy, systemd, firewall, chrony, environment dan direktori data.

**Review:** port publik hanya HTTPS dan UDP WebRTC; RTSP/API internal loopback; CA internal hanya dipasang di laptop admin/tablet tim, PC ATC tidak disentuh; data persisten, auto-delete mati, instruksi dependency `libx264` jelas.

### C10 — Inspeksi rekaman dan panduan operasi
`tools/check_recording.py`, README final, manifest, prosedur operator dan pemeriksaan dataset.

**Review:** alat melaporkan resolusi/FPS/durasi/frame/timestamp/gap/ukuran per segmen tanpa memodifikasi file asli; hasil pemeriksaan dapat ditinjau.

### C11 — Kandidat Fase 1
Integrasi kode, konfigurasi final, perbaikan temuan checklist, pencatatan versi dan persiapan uji lapangan.

**Review:** kriteria C1–C10 lulus; tidak ada blocker integritas/kehilangan data; kandidat siap diuji di Fedora. Kesiapan lapangan baru dinyatakan setelah checklist pengujian lulus.

## Tracking

Status yang disarankan: Belum mulai / Dikerjakan / Siap review / Lulus review / Terblokir.

| Kode | Status | PR/commit | Catatan |
|---|---|---|---|
| C1 | Belum mulai | | |
| C2 | Belum mulai | | |
| C3 | Belum mulai | | |
| C4 | Belum mulai | | |
| C5 | Belum mulai | | |
| C6 | Belum mulai | | |
| C7 | Belum mulai | | |
| C8 | Belum mulai | | |
| C9 | Belum mulai | | |
| C10 | Belum mulai | | |
| C11 | Belum mulai | | |

KSS, PVT, audio, model ML, inferensi, dan dashboard prediksi berada di luar C1–C11. Pertahankan kontrak integrasi dasar berupa `session_id`, timestamp server, dan event endpoint.
