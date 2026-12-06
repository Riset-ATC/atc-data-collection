# Checklist Pengujian

Jalankan sebelum pengambilan data sungguhan. Simpan bukti tiap butir; jangan menandai lulus hanya karena UI tampil.

## Data uji

- Tanggal / pelaksana:
- Commit aplikasi:
- Fedora / MediaMTX / FFmpeg / Python:
- Kamera dan firmware:
- Browser dan perangkat:
- Jaringan:
- Sisa disk sebelum uji:

| ID | Hasil (Lulus/Gagal/N/A) | Bukti / catatan |
|---|---|---|
| | | |

## A. Konfigurasi

- [ ] A1. Backend dan frontend berjalan dari README pada checkout bersih.
- [ ] A2. Semua kamera tampil di live view.
- [ ] A3. Control API, RTSP, dan `/internal/*` tidak bisa dijangkau dari LAN.
- [ ] A4. Rekaman masih ada setelah lebih dari 24 jam (`recordDeleteAfter: 0s`).
- [ ] A5. `.env`, sandi, token, video, dan data riset tidak masuk git.
- [ ] A6. Shift, penugasan, dan event tetap benar setelah refresh dan restart backend.

## B. Shift

- [ ] B1. Login valid berhasil, sandi salah ditolak, logout mengakhiri akses.
- [ ] B2. Buat partisipan dan shift `prepared`. Subjek yang sama untuk dua meja ditolak.
- [ ] B3. Mulai shift ditolak bila kamera wajah belum tersedia, disk di bawah ambang, atau ada shift lain yang merekam.
- [ ] B4. Sesi 1 dimulai dari segmen pertama, bukan dari klik. `auto_stop_at` = segmen pertama + `ATC_SHIFT_MAX_HOURS`.
- [ ] B5. **Ganti sesi**:
  - subjek kedua meja tertukar;
  - tablet langsung menampilkan baseline baru;
  - klik ganda tidak melompati sesi;
  - diulang beberapa kali menghasilkan sesi 3, 4, …;
  - setelah selesai ada folder `Sesi1` … `SesiN`.
- [ ] B6. Hentikan shift bekerja di sesi mana pun dan menutup penugasan yang terbuka.
- [ ] B7. Auto-stop di mode uji terjadi tepat pada batas shift.
- [ ] B8. Browser admin ditutup setelah Mulai: auto-stop dan rekaman tetap berjalan.
- [ ] B9. Klik Mulai/Hentikan berulang tidak menggandakan event, file, atau manifest.
- [ ] B10. Kamera wajah gagal saat Mulai: semua kamera dihentikan, shift kembali `prepared`, alasan tampil di UI.
- [ ] B11. Kamera atas tidak tersambung: shift tetap berjalan dan peringatan tampil.

## C. File dan metadata

- [ ] C1. File semua kamera ada di folder yang benar (`Sesi/Meja/Wajah|Atas`).
- [ ] C2. Jeda di titik Ganti sesi ±0,3 detik dan tercatat di event `recording_cut`.
- [ ] C3. File bisa dibuka ffprobe dan tool analisis tim (MP4 + Opus: VLC, Chrome, FFmpeg).
- [ ] C4. Per file: resolusi, FPS aktual, durasi, jumlah frame, ukuran, dan interval antar-frame. Pipeline tidak memaksa CFR.
- [ ] C5. Hook segmen tercatat satu kali per file dan terkait ke shift, meja, dan kamera yang benar.
- [ ] C6. Shift tidak `finalized` sebelum semua file dan manifest siap.
- [ ] C7. Manifest memuat penugasan per sesi, segmen dengan `file_start_at`, dan event. Path tidak memuat nama asli.
- [ ] C8. Waktu di nama file, PTS, event, dan waktu Ganti sesi cocok; selisihnya dicatat.

## D. Gangguan

- [ ] D1. WiFi admin putus: live view berhenti, rekaman berlanjut, lalu live view tersambung ulang.
- [ ] D2. WiFi tablet putus: video dan auto-stop tidak terpengaruh, dan tablet pulih tanpa form menumpuk.
- [ ] D3. Kamera dicabut saat merekam:
  - event dan peringatan muncul;
  - file sebelumnya utuh;
  - stream pulih setelah kamera dipasang lagi.
- [ ] D4. Restart FastAPI saat merekam: rekaman berlanjut, jadwal pulih dari database.
- [ ] D5. FastAPI mati melewati auto-stop: setelah hidup, stop dijalankan dengan waktu efektif = waktu terjadwal.
- [ ] D6. Restart MediaMTX: file lama utuh, rekaman di-PATCH ulang, jeda tercatat.
- [ ] D7. Disk rendah (disimulasikan): Mulai ditolak.
- [ ] D8. Layanan systemd pulih otomatis setelah crash dan reboot.

## E. Akses

- [ ] E1. Dashboard HTTPS tanpa peringatan di laptop admin yang sudah memasang CA.
- [ ] E2. Semua live view berjalan bersamaan dari WiFi lokasi; UDP 8189 tidak diblokir.
- [ ] E3. Endpoint admin wajib login; token WHEP salah atau kedaluwarsa ditolak.
- [ ] E4. Token tablet hanya berlaku untuk mejanya sendiri.
- [ ] E5. Mengganti kode PVT mencabut semua perangkat lama.
- [ ] E6. *Client isolation* WiFi lokasi dicek: tablet bisa menjangkau server.

## F. Kamera di server

- [ ] F1. Catat format, resolusi, dan FPS yang didukung tiap kamera (`v4l2-ctl --list-formats-ext`).
- [ ] F2. Pemetaan port USB stabil setelah reboot dan benar per meja.
- [ ] F3. Empat kamera berjalan bersamaan ≥ 30 menit tanpa error bandwidth USB (`dmesg`).
- [ ] F4. 720p dan ≥ 20 FPS aktual di pencahayaan lokasi. Catat eksposur dan blur.
- [ ] F5. Mic kamera wajah terekam dan jernih (dengarkan potongan rekaman).
- [ ] F6. AI tracking OBSBOT tetap aktif setelah cabut-pasang dan reboot. Tim ML menilai framing dan blur, termasuk saat operator bertukar meja.
- [ ] F7. Catat CPU, RAM, suhu, dan ukuran data per jam (`tools/uji_lapangan`).

## G. Waktu dan kualitas dataset

- [ ] G1. Status chrony, jam sistem, dan zona waktu dicatat.
- [ ] G2. Rekam jam yang terverifikasi, lalu bandingkan dengan waktu file dan PTS.
- [ ] G3. Laporan `tools/uji_lapangan/report.py` disimpan.
- [ ] G4. Tim analisis menyetujui kualitas dan bitrate pada resolusi asli.
- [ ] G5. Jeda kamera atau restart bisa ditemukan dari event bertimestamp.
- [ ] G6. Waktu jawaban kuesioner bisa dipetakan ke posisi di video meja dan subjek yang tepat.

## K. Tablet, kuesioner, PVT

- [ ] K1. Tautan tablet dibuka sekali dan tetap berlaku lintas shift.
- [ ] K2. Setelah Mulai shift, tablet tiap meja menampilkan baseline untuk subjek yang benar, lalu jadwal berkala berjalan.
- [ ] K3. Setelah Ganti sesi, jawaban tercatat ke subjek yang benar.
- [ ] K4. Tunda, pengingat, getar, dan slot terlewat tercatat dengan status dan waktu server yang benar.
- [ ] K5. Akhir shift: form yang belum dimulai menjadi `MISSED`, form yang sedang diisi mendapat masa tenggang 5 menit.
- [ ] K6. PVT awal hanya sebelum Mulai shift, PVT akhir hanya setelah shift selesai.
- [ ] K7. Ekspor Excel cocok dengan dashboard, dan tautan File membuka video bila .xlsx disimpan di folder rekaman shift.

## H. Penerimaan lapangan

- [ ] H1. Satu shift penuh di lokasi dengan semua kamera dan beberapa kali Ganti sesi.
- [ ] H2. Satu shift dihentikan manual dan satu auto-stop. File, event, penugasan, dan manifest benar.
- [ ] H3. Semua file bisa dibuka dan memenuhi target, atau penyimpangannya dicatat.
- [ ] H4. Kapasitas disk cukup untuk jadwal pengambilan data.
- [ ] H5. Salinan cadangan video dan metadata dibuat dan bisa dibaca.
- [ ] H6. Konfigurasi, versi, log, dan laporan uji diarsipkan.

## Kriteria lulus

- Tidak ada rekaman yang hilang tanpa terdeteksi; setiap gangguan punya event.
- Ganti sesi tidak menghilangkan data, dan batas sesi tercatat tepat.
- WiFi putus tidak menghentikan rekaman.
- Setiap file bisa dipetakan ke shift, sesi, meja, kamera, dan subjek.
- Kualitas video diterima tim analisis.

Bila gagal pada integritas data, pemetaan subjek, Ganti sesi, atau auto-stop, platform belum siap untuk data riset.
