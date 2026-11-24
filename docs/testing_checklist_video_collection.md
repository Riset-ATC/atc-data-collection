# Checklist Pengujian Platform Video Collection

Jalankan setelah C1–C11 siap. Pengujian mode dev dan penerimaan Fedora dibedakan. Simpan bukti dan catatan; jangan tandai lulus hanya karena UI tampil.

> **Model shift (rev. 2026-11-19):** 1 shift = 2 sesi × 60 menit. Start shift menyalakan rekaman kedua meja. Di menit 60 sesi 1 berakhir dan masa pergantian operator dimulai tanpa menghentikan rekaman. Sesi 2 berjalan 60 menit sejak pergantian selesai, lalu rekaman berhenti otomatis. Lihat arsitektur §5 dan §17.5.

## Data uji

- Tanggal/pelaksana:
- Commit aplikasi:
- Fedora / MediaMTX / FFmpeg / Python:
- Kamera/firmware:
- Browser dan perangkat:
- Jaringan:
- Sisa disk sebelum uji:

| ID | Hasil (Lulus/Gagal/N/A) | Bukti/catatan |
|---|---|---|
| | | |

## A. Dev dan konfigurasi

- [ ] A1. Jalankan backend/frontend dari README pada checkout bersih.
- [ ] A2. Jalankan dua kamera virtual; kedua path tampil dan live view WHEP bekerja.
- [ ] A3. Control API, FastAPI internal, dan RTSP tidak terekspos ke LAN.
- [ ] A4. `recordDeleteAfter: 0s`; file tidak terhapus otomatis setelah 24 jam.
- [ ] A5. `.env`, sandi, token, video/data riset tidak masuk Git.
- [ ] A6. Shift, penugasan, dan event tetap benar setelah refresh dan restart backend.

## B. Shift dan kontrol

- [ ] B1. Login valid berhasil, sandi salah ditolak, logout mengakhiri akses.
- [ ] B2. Buat subjek (`subject_id` dibuat sistem) dan shift `prepared` (subjek A → meja 1, B → meja 2); penugasan sesi 2 otomatis kebalikannya.
- [ ] B3. Shift ditolak bila subjek yang sama dipilih untuk kedua meja, atau subjek tidak terdaftar.
- [ ] B4. Start shift ditolak bila stream salah satu meja belum tersedia, disk di bawah ambang, atau ada shift lain yang sedang merekam.
- [ ] B5. (Rev. 24/11) Start mencatat waktu server; sesi 1 dimulai dari segmen pertama, bukan klik; auto-stop = segmen pertama + `ATC_SHIFT_MAX_HOURS` (8 jam); tidak ada pergantian otomatis di menit 60 (hanya tanda di Monitor).
- [ ] B6. (Rev. 24/11) **Ganti sesi**: tekan sebelum menit 60 (mis. menit 57) → sesi 1 berakhir dan sesi 2 mulai pada waktu klik (event `session_changed`), subjek kedua meja tertukar, tablet langsung menampilkan baseline baru; ulangi beberapa kali → sesi 3, 4, … dengan operator bergantian; klik ganda tidak melompati sesi; rekaman **tidak** berhenti; setelah finalisasi folder berisi `Sesi1` … `SesiN`.
- [ ] B7. Uji auto-stop dengan mode uji (sesi 1 dan sesi 2 sama panjang di manifest), lalu verifikasi sekali dengan durasi penuh (2 × 60 menit + pergantian) sebelum shift riset.
- [ ] B8. Stop manual bekerja di sesi mana pun, menutup penugasan yang terbuka, dan menyimpan waktu aktual.
- [ ] B9. Tutup/refresh browser admin setelah start: timer tukar, auto-stop, dan rekaman server tetap bekerja.
- [ ] B10. Request start/stop berulang tidak menduplikasi finalisasi, event, file, atau manifest.
- [ ] B11. PATCH salah satu meja gagal saat Start: shift dibatalkan, meja yang sempat merekam dihentikan, alasan tampil jelas di UI (arsitektur §17.5).
- [ ] B12. Penugasan subjek tidak bisa diubah setelah shift `recording` (UI dan API menolak).

## C. File, segmen, dan metadata

- [ ] C1. Rekam shift uji dengan sumber virtual; fMP4 kedua meja ada di folder `<shift_id>/` yang tepat.
- [ ] C2. Rekaman tiap meja menerus melewati titik tukar subjek: tidak ada jeda frame di sekitar menit 60 (cek PTS/interval antar-frame).
- [ ] C3. File bisa dibuka/diproses dengan ffprobe dan tool analisis yang dituju.
- [ ] C4. Per segmen periksa resolusi, FPS aktual, durasi, frame count, ukuran, PTS dan interval antar-frame.
- [ ] C5. Pastikan pipeline tidak memaksa CFR sehingga menyamarkan frame drop/gap.
- [ ] C6. Hook create/complete tercatat satu kali dan terkait shift + meja yang benar.
- [ ] C7. Stop menunggu segmen akhir kedua meja; shift tidak `finalized` sebelum file dan manifest siap.
- [ ] C8. Cocokkan waktu nama segmen, PTS, event, `first_segment_at`, waktu tukar, dan waktu stop; catat selisih.
- [ ] C9. Manifest memuat shift, penugasan subjek per meja per waktu, event dan segmen; path tidak memuat nama asli.
- [ ] C10. Dari manifest, potongan "subjek X di meja Y" dapat dihitung tepat (offset dalam file) untuk kedua sesi.
- [ ] C11. Rekaman tetap ada setelah restart dan lebih dari 24 jam.

## D. Gangguan dan pemulihan

- [ ] D1. Putus WiFi admin saat rekam: live view boleh berhenti, rekaman lokal berlanjut.
- [ ] D2. Pulihkan WiFi: live view reconnect tanpa mengubah recording.
- [ ] D3. Restart/putus WiFi tablet tidak memengaruhi video, tukar subjek, maupun auto-stop.
- [ ] D4. Cabut kamera saat rekam: alarm/event, file sebelum putus utuh, jeda tercatat, stream pulih setelah kamera kembali.
- [ ] D5. Restart FFmpeg: gap tercatat dan stream kembali.
- [ ] D6. Restart FastAPI saat rekam: MediaMTX tetap merekam; shift dan timer pulih dari DB.
- [ ] D7. FastAPI mati melewati jadwal tukar atau stop: setelah hidup, aksi dijalankan dengan waktu efektif = waktu terjadwal, dan keterlambatan tercatat di event.
- [ ] D8. Restart MediaMTX: segmen lengkap sebelumnya utuh; rekaman di-PATCH ulang dan status direkonsiliasi; gap tercatat.
- [ ] D9. Ganggu finalisasi: sistem tidak melaporkan sukses prematur.
- [ ] D10. Simulasikan disk rendah/penuh secara aman di dev: start baru ditolak dan error tulis terlihat.
- [ ] D11. Service systemd pulih otomatis tanpa menghapus konfigurasi/rekaman.

## E. HTTPS, WHEP, dan akses

- [ ] E1. Admin mengakses HTTPS tanpa peringatan sertifikat.
- [ ] E2. Dua WHEP live view berjalan bersamaan dari jaringan target.
- [ ] E3. UDP 8189 diuji; catat client isolation atau pemblokiran UDP.
- [ ] E4. Bila UDP diblokir, kegagalan live view jelas dan rekaman tetap aman.
- [ ] E5. Tablet/laptop tim mempercayai CA internal Caddy; PC ATC tidak diubah.
- [ ] E6. Endpoint admin terlindungi; endpoint internal tidak dapat dipanggil dari LAN.
- [ ] E7. Token WHEP salah/kedaluwarsa ditolak.
- [ ] E8. Port Control API dan RTSP tidak dapat dijangkau lewat WiFi.
- [ ] E9. Token tablet hanya bisa membaca/menjawab untuk meja-nya sendiri; kode PVT yang diganti mencabut semua perangkat lama.

## F. Kamera Obsbot di Fedora

Uji Rexus/kamera virtual membuktikan pipeline dasar, bukan kompatibilitas dua Obsbot.

- [ ] F1. Catat device V4L2 serta format, resolusi, FPS yang benar-benar tersedia.
- [ ] F2. Pemetaan `/dev/v4l/by-path` stabil setelah reboot dan benar per meja.
- [ ] F3. Dua kamera berjalan bersamaan minimal 30 menit; catat error USB, FPS dan frame drop.
- [ ] F4. Verifikasi mode 16:9 sekitar 480p dan ≥20 FPS aktual.
- [ ] F5. Uji di pencahayaan lokasi: eksposur, blur, FPS dan kualitas mata/wajah.
- [ ] F6. AI tracking tetap aktif setelah cabut-pasang/reboot; tim ML menilai framing dan blur, termasuk saat operator bertukar meja di menit 60.
- [ ] F7. FFmpeg menggunakan `libx264`; hasil kompatibel dengan fMP4 dan WebRTC.
- [ ] F8. Catat CPU, RAM, suhu, disk I/O, bitrate dan ukuran data dua kamera.

## G. Waktu dan kualitas dataset

- [ ] G1. Catat status chrony, jam sistem, dan zona waktu.
- [ ] G2. Rekam jam server/stopwatch terverifikasi dan bandingkan dengan event/PTS segmen.
- [ ] G3. Jalankan `tools/check_recording.py` dan simpan laporannya.
- [ ] G4. Catat selisih timestamp empiris serta delay capture/driver/encode yang terukur.
- [ ] G5. Tim analisis menilai sampel pada resolusi asli dan menyetujui kualitas/bitrate.
- [ ] G6. Gap kamera/restart dapat ditemukan berdasarkan event bertimestamp.
- [ ] G7. Waktu prompt/jawaban KSS/SP7 (waktu server) dapat dipetakan ke posisi di video meja dan subjek yang tepat.

## K. Tablet, kuesioner, dan PVT

Tampilan halaman tablet (`/p/`) dan PVT (`/pvt/`) mengikuti branch kuesioner dan tidak diubah; yang diuji adalah perilakunya dengan backend FastAPI.

- [ ] K1. Tautan tablet per meja dibuka sekali; tablet tetap berfungsi lintas shift tanpa login ulang.
- [ ] K2. Setelah Start shift, tablet tiap meja menampilkan subjek yang benar dan jadwal KSS/SP7 berjalan sesuai aturan branch kuesioner.
- [ ] K3. Selama masa pergantian tablet menampilkan layar tunggu; setelah sesi 2 dimulai (klik atau batas waktu), tablet melayani subjek baru di meja itu; jawaban sebelum dan sesudah pergantian tercatat ke subjek yang benar.
- [ ] K4. Tunda, reminder, dan slot terlewat tercatat dengan status dan waktu server yang benar.
- [ ] K5. Tablet putus WiFi lalu kembali: status pulih, tanpa form menumpuk; slot selama terputus tercatat sesuai aturan.
- [ ] K6. Akhir shift (auto-stop atau manual): form yang belum dimulai menjadi `MISSED`, yang sedang diisi diberi masa tenggang sesuai aturan.
- [ ] K7. PVT PRE hanya bisa dikerjakan sebelum shift dimulai, PVT POST hanya setelah shift selesai; hasil tersimpan per `subject_id` + shift + fase.
- [ ] K8. Ekspor kuesioner dan PVT per shift lengkap dan cocok dengan dashboard.

## H. Penerimaan lapangan

- [ ] H1. Satu shift dua kamera penuh (2 × 60 menit) pada setup lapangan, termasuk masa pergantian di menit 60; catat lama pergantian sebenarnya untuk menilai `ATC_HANDOVER_TIMEOUT_S`.
- [ ] H2. Soak tambahan sesuai kebutuhan; target desain dua kamera serentak, cadangan hingga 4 jam.
- [ ] H3. Admin/tablet di WiFi lokasi; putus-pulihkan WiFi dan pastikan rekaman aman.
- [ ] H4. Satu shift stop manual dan satu auto-stop; file, event, penugasan, durasi, manifest benar.
- [ ] H5. Semua segmen dari dua meja dapat dibuka dan memenuhi target atau penyimpangannya dicatat.
- [ ] H6. Hitung kapasitas dan pastikan tidak ada auto-delete.
- [ ] H7. Buat backup salinan video/metadata dan pastikan salinan dapat dibaca.
- [ ] H8. Arsipkan konfigurasi, versi, log, laporan ffprobe, timestamp, dan penilaian kualitas.

## Kriteria lulus

- Tidak ada kehilangan rekaman tanpa terdeteksi; gangguan punya event/gap yang bisa ditinjau.
- Masa pergantian di menit 60 tidak memutus rekaman; akhir sesi 1 dan awal sesi 2 tercatat tepat.
- Stop manual dan auto-stop (60 menit setelah sesi 2 dimulai) menghasilkan finalisasi yang benar.
- WiFi monitoring terputus tidak menghentikan rekaman lokal.
- Segmen dapat diputar dan dipetakan ke shift, meja, dan subjek yang tepat.
- Dua Obsbot berjalan serentak di Fedora pada target yang disepakati dan kualitasnya diterima tim analisis.
- Backup dan bukti pengujian tersedia.

Jika gagal pada integritas data, pemetaan subjek/shift, tukar subjek, atau auto-stop, platform belum siap mengumpulkan dataset riset.
