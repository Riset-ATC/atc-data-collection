# web/participant/ — Website peserta (HP/tablet)

Halaman yang dibuka operator ATC untuk mengisi KSS dan SP-7. Dilayani di `/p/`. **Hanya KSS/SP-7; tidak ada tes PVT** (DEC-21).

## File

| File | Fungsi |
|---|---|
| `index.html` | Kerangka halaman: kepala, `#banner` (pengingat, `aria-live="polite"`), dan `#main` (kartu isi) |
| `app.js` | Seluruh logika peserta (lihat di bawah) |
| `styles.css` | Tampilan tablet: tombol besar, kontras tinggi, responsif layar kecil |

## Cara kerja `app.js`

1. **Masuk:** token dibaca dari URL hash `/p/#t=<token>` (per orang) atau `/p/#s=<token>` (per tablet/stasiun, DEC-25), disimpan di `localStorage`, lalu hash dihapus dari URL (`history.replaceState`). Token tidak dikirim di query string.
2. **Polling:** `GET /api/participant/me/status` tiap **5 detik**. Permintaan ini sekaligus *heartbeat* untuk status online/offline di dashboard peneliti. Tampilan selalu berasal dari status **server**, sehingga refresh atau reconnect melanjutkan keadaan yang sama.
   Pada tautan tablet, siapa yang dilayani ditentukan server dari sesi aktif; saat orangnya berganti, draf dan kunci idempotency orang sebelumnya dibuang dari penyimpanan tab. Kepala halaman menampilkan slot, `subject_id`, dan label sesi.
3. **Kartu yang ditampilkan:**
   - "Menunggu sesi berikutnya" bila tidak ada sesi aktif untuk slot itu, termasuk setelah sesi terakhir shift berakhir: tablet **kosong dari partisipan** (tanpa `subject_id`; draf lokal dibuang) tetapi tetap terpasang ke tempatnya. Halaman berganti sendiri saat peneliti menekan Mulai;
   - menunggu sesi dimulai (`DRAFT`);
   - tidak ada kuesioner + countdown ke jadwal berikutnya (hanya tampilan);
   - kuesioner tersedia: **Mulai Mengisi** dan **Tunda karena tugas operasional** (`reason` tetap `tugas_operasional`);
   - sudah ditunda: **Saya siap mengisi sekarang** (tanpa tombol tunda lagi);
   - form KSS + SP-7 (`IN_PROGRESS`): tanpa nilai bawaan, tombol **Simpan jawaban** aktif hanya setelah keduanya terpilih;
   - sesi selesai.
4. **Banner pengingat:** teks halus di atas halaman; **tanpa popup, tanpa suara**. **Getar (tambahan 23/11, di luar branch kuesioner):** hanya untuk kuesioner **berkala**, yaitu saat jatuh tempo dan tiap pengingat baru (`LATE_START` tiap 2 menit, `DEFER` sekali); baseline tidak bergetar. Satu getar per kejadian (`navigator.vibrate`, jalan di HTTP). Chrome baru mengizinkan getar setelah layar diketuk sekali sejak halaman dibuka (biasanya sudah terjadi saat mengisi baseline); tablet tanpa motor getar diam saja. Ada dua jenis dari server: pengingat terlambat-mulai (`LATE_START`) dan pengingat penundaan (`DEFER`, DEC-22). Setelah banner dirender, `app.js` mengirim *ack* (`/reminders/:id/ack`) sebagai bukti ditampilkan (bukan bukti dibaca).
5. **Submit aman:** kunci `Idempotency-Key` dibuat sekali per assessment (disimpan di `sessionStorage`), sehingga ketuk ganda atau retry tidak menduplikasi. Draf jawaban juga di `sessionStorage` agar tidak hilang saat refresh. Konfirmasi "Jawaban tersimpan" hanya muncul setelah server menjawab.
6. Waktu ditampilkan WIB.

## Hubungan dengan folder lain

| Terhubung ke | Cara |
|---|---|
| `../shared/common.js` | `Q.h` (pembuat elemen), `Q.wib`, `Q.duration`, `Q.serverOffset`, `Q.randomKey` |
| `../shared/instruments.js` | Label KSS/SP-7 (`window.INSTRUMENTS`) |
| `../../src/app.js` | Rute `/api/participant/...` (identitas dari token; peserta tidak mengirim ID) |
| `../../src/services/assessments.js` | Logika di balik setiap tombol (start/submit/defer/ack) dan bentuk status |
| `../../tests/http.test.js` | Menguji bahwa file ini tidak memuat rute/modul PVT dan peserta tidak bisa mengakses data peserta lain |

## Catatan

- Layar yang tidur atau tab yang tidak aktif **tidak menerima** pengingat maupun getar (tidak ada push notification). **[Keputusan 23/11]** Tablet dibiarkan menyala selama shift (Opsi Pengembang → *Tetap aktif*, berlaku saat dicas) dengan halaman ini disematkan.
- UI belum diuji otomatis di browser sungguhan; lakukan uji manual dua browser (`../../README.md` §4).
