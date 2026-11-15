# Checklist Pengujian Platform Video Collection

Jalankan setelah C1–C11 siap. Pengujian mode dev dan penerimaan Fedora dibedakan. Simpan bukti dan catatan; jangan tandai lulus hanya karena UI tampil.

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
- [ ] A6. Sesi/event tetap benar setelah refresh dan restart backend.

## B. Sesi dan kontrol

- [ ] B1. Login valid berhasil, sandi salah ditolak, logout mengakhiri akses.
- [ ] B2. Buat peserta dan sesi prepared; kode duplikat/tidak valid ditolak.
- [ ] B3. Start ditolak jika stream meja belum tersedia atau disk di bawah ambang.
- [ ] B4. Bentrok peserta/meja aktif ditolak server-side.
- [ ] B5. Start mencatat waktu server; timer 2 jam mulai saat rekaman benar-benar aktif/segmen pertama, bukan klik.
- [ ] B6. Stop manual lebih awal bekerja dan menyimpan durasi aktual.
- [ ] B7. Uji auto-stop dengan timer dipercepat di dev, lalu verifikasi sekali dengan durasi penuh sebelum sesi riset.
- [ ] B8. Tutup/refresh browser admin setelah start: timer dan recording server tetap bekerja.
- [ ] B9. Request start/stop berulang tidak menduplikasi finalisasi, event, file, atau manifest.
- [ ] B10. “Mulai keduanya” diuji saat satu meja gagal; UI menunjukkan hasil parsial dan kebijakan yang dijalankan.

## C. File, segmen, dan metadata

- [ ] C1. Rekam sumber virtual 10 menit; fMP4 ada di folder kode peserta/UUID sesi yang tepat.
- [ ] C2. File bisa dibuka/diproses dengan ffprobe dan tool analisis yang dituju.
- [ ] C3. Per segmen periksa resolusi, FPS aktual, durasi, frame count, ukuran, PTS dan interval antar-frame.
- [ ] C4. Pastikan pipeline tidak memaksa CFR sehingga menyamarkan frame drop/gap.
- [ ] C5. Hook create/complete tercatat satu kali dan terkait sesi yang benar.
- [ ] C6. Stop menunggu segmen akhir; sesi tidak `finalized` sebelum file dan manifest siap.
- [ ] C7. Cocokkan waktu nama segmen, PTS, event, `started_at` dan `stopped_at`; catat selisih.
- [ ] C8. Manifest memuat sesi, meja, peserta, waktu, event dan segmen; path tidak memuat nama asli.
- [ ] C9. Rekaman tetap ada setelah restart dan lebih dari 24 jam.

## D. Gangguan dan pemulihan

- [ ] D1. Putus WiFi admin saat rekam: live view boleh berhenti, rekaman lokal berlanjut.
- [ ] D2. Pulihkan WiFi: live view reconnect tanpa mengubah recording.
- [ ] D3. Restart/putus WiFi tablet tidak memengaruhi video. (KSS offline diuji pada fase KSS.)
- [ ] D4. Cabut kamera saat rekam: alarm/event, file sebelum putus utuh, jeda tercatat, stream pulih setelah kamera kembali.
- [ ] D5. Restart FFmpeg: gap tercatat dan stream kembali.
- [ ] D6. Restart FastAPI saat rekam: MediaMTX tetap merekam; sesi pulih dari DB.
- [ ] D7. Restart MediaMTX: segmen lengkap sebelumnya utuh; status sesi direkonsiliasi; gap tercatat.
- [ ] D8. Ganggu finalisasi: sistem tidak melaporkan sukses prematur.
- [ ] D9. Simulasikan disk rendah/penuh secara aman di dev: start baru ditolak dan error tulis terlihat.
- [ ] D10. Service systemd pulih otomatis tanpa menghapus konfigurasi/rekaman.

## E. HTTPS, WHEP, dan akses

- [ ] E1. Admin mengakses HTTPS tanpa peringatan sertifikat.
- [ ] E2. Dua WHEP live view berjalan bersamaan dari jaringan target.
- [ ] E3. UDP 8189 diuji; catat client isolation atau pemblokiran UDP.
- [ ] E4. Bila UDP diblokir, kegagalan live view jelas dan rekaman tetap aman.
- [ ] E5. Tablet/laptop tim mempercayai CA internal Caddy; PC ATC tidak diubah.
- [ ] E6. Endpoint admin terlindungi; endpoint internal tidak dapat dipanggil dari LAN.
- [ ] E7. Token WHEP salah/kedaluwarsa ditolak.
- [ ] E8. Port Control API dan RTSP tidak dapat dijangkau lewat WiFi.

## F. Kamera Obsbot di Fedora

Uji Rexus/kamera virtual membuktikan pipeline dasar, bukan kompatibilitas dua Obsbot.

- [ ] F1. Catat device V4L2 serta format, resolusi, FPS yang benar-benar tersedia.
- [ ] F2. Pemetaan `/dev/v4l/by-path` stabil setelah reboot dan benar per meja.
- [ ] F3. Dua kamera berjalan bersamaan minimal 30 menit; catat error USB, FPS dan frame drop.
- [ ] F4. Verifikasi mode 16:9 sekitar 480p dan ≥20 FPS aktual.
- [ ] F5. Uji di pencahayaan lokasi: eksposur, blur, FPS dan kualitas mata/wajah.
- [ ] F6. AI tracking tetap aktif setelah cabut-pasang/reboot; tim ML menilai framing dan blur.
- [ ] F7. FFmpeg menggunakan `libx264`; hasil kompatibel dengan fMP4 dan WebRTC.
- [ ] F8. Catat CPU, RAM, suhu, disk I/O, bitrate dan ukuran data dua kamera.

## G. Waktu dan kualitas dataset

- [ ] G1. Catat status chrony, jam sistem, dan zona waktu.
- [ ] G2. Rekam jam server/stopwatch terverifikasi dan bandingkan dengan event/PTS segmen.
- [ ] G3. Jalankan `tools/check_recording.py` dan simpan laporannya.
- [ ] G4. Catat selisih timestamp empiris serta delay capture/driver/encode yang terukur.
- [ ] G5. Tim analisis menilai sampel pada resolusi asli dan menyetujui kualitas/bitrate.
- [ ] G6. Gap kamera/restart dapat ditemukan berdasarkan event bertimestamp.

## H. Penerimaan lapangan

- [ ] H1. Satu sesi dua kamera penuh selama 2 jam pada setup lapangan.
- [ ] H2. Soak tambahan sesuai kebutuhan; target desain dua kamera serentak, cadangan hingga 4 jam.
- [ ] H3. Admin/tablet di WiFi lokasi; putus-pulihkan WiFi dan pastikan rekaman aman.
- [ ] H4. Satu sesi stop manual dan satu auto-stop; file, event, durasi, manifest benar.
- [ ] H5. Semua segmen dari dua meja dapat dibuka dan memenuhi target atau penyimpangannya dicatat.
- [ ] H6. Hitung kapasitas dan pastikan tidak ada auto-delete.
- [ ] H7. Buat backup salinan video/metadata dan pastikan salinan dapat dibaca.
- [ ] H8. Arsipkan konfigurasi, versi, log, laporan ffprobe, timestamp, dan penilaian kualitas.

## Kriteria lulus

- Tidak ada kehilangan rekaman tanpa terdeteksi; gangguan punya event/gap yang bisa ditinjau.
- Stop manual dan auto-stop dua jam menghasilkan finalisasi yang benar.
- WiFi monitoring terputus tidak menghentikan rekaman lokal.
- Segmen dapat diputar dan dipetakan ke sesi/meja yang tepat.
- Dua Obsbot berjalan serentak di Fedora pada target yang disepakati dan kualitasnya diterima tim analisis.
- Backup dan bukti pengujian tersedia.

Jika gagal pada integritas data, pemetaan sesi, atau auto-stop, platform belum siap mengumpulkan dataset riset.
