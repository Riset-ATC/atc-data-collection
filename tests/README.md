# tests/ — Tes otomatis

Memakai `node:test` bawaan Node, tanpa library tambahan. Jalankan dari `questionnaire/`:

```bash
npm test      # node --test --test-concurrency=1 tests/   → 84 tes
npm run e2e   # lihat ../scripts/README.md
```

Tes scheduler memakai **fake clock** (`../src/clock.js`) dan database `:memory:`, sehingga seluruh siklus 15 menit/2 menit/5 menit berjalan dalam milidetik, tanpa menunggu waktu sungguhan (CLAUDE.md §10). Angka dalam tanda kurung siku, misalnya `[7]`, merujuk nomor butir di CLAUDE.md §10.

## File

| File | Isi (butir §10) |
|---|---|
| `helpers.js` | Pembantu bersama: `makeCtx` (DB memori + fake clock), `setupTwoParticipants`, `completeCurrent` (isi baseline/periodik), `current`, `rows`, `runFor` (majukan jam sambil `tick`), `startHttp` (server HTTP sementara), `RESEARCHER_KEY`, `MIN` |
| `scheduler.test.js` | Dua peserta independen `[3]`; tidak ada periodik sebelum baseline `[4]`; due tepat `anchor+15m`, `+30m` `[5]`; reminder `+2/+4/+6m` `[6]`; slot terlewat → `MISSED` tanpa backlog `[8a/8b]`; `DEFERRED`, resume, `MISSED` `[9, 9b]`; pengingat penundaan 5 menit DEC-22 `[9c, 9d]`; akhir sesi dan grace; scheduler idempoten |
| `assessment.test.js` | `started_at` sekali; `submitted_at` dari jam server; skor di luar rentang ditolak; `Idempotency-Key` wajib dan retry tidak menggandakan; tanpa skor bawaan; restart dan refresh mempertahankan status `[7, 10]` |
| `pvt.test.js` | PRE/POST terpisah; impor ulang idempoten; `pvt_run_id` konflik; `COMPLETED` ganda; subjek/sesi tidak dikenal; flag waktu; parse JSON/JSONL; **siklus sesi tanpa data PVT** `[11, 12]`; ekspor CSV PVT |
| `http.test.js` | Lewat HTTP sungguhan: peserta A tidak bisa mengakses B; token peserta ditolak di rute peneliti; situs peserta tidak membuka rekaman/DB/path traversal; **frontend tanpa PVT**; validasi submit; batas body; interval uji hanya di MODE UJI; alur penuh dan ekspor `[11–14]` |
| `recordings.test.js` | Membaca run pilot (fixture) dan menautkannya dengan offset tercatat; **opsi A**: kandidat beririsan, tautan otomatis saat sesi ditutup, run yang baru selesai setelah penutupan, run melintasi dua sesi (tidak otomatis), penolakan path aneh, folder pilot tidak ada. Memakai folder `results/raw` sementara, bukan `pilot/` sungguhan |
| `session-duration.test.js` | DEC-23: default 60 menit, tutup otomatis tepat pada batas, slot pada batas tidak dibuat, grace setelah tutup otomatis, `next_due_at` kosong menjelang akhir, penutupan oleh peneliti, sesi lama tanpa batas, validasi durasi/shift, shift di ekspor |
| `deletion.test.js` | DEC-24: hapus sesi (semua baris anak hilang, tanpa baris yatim, skor tidak tersisa di audit, tombstone), konfirmasi wajib, `ACTIVE` ditolak, token sesi terhapus tidak berlaku, hapus subjek (ditolak bila masih di sesi), otorisasi HTTP |
| `tablets.test.js` | DEC-26: tambah/hapus tablet (jumlah bebas, nomor tidak dipakai ulang), taruh peserta + **tautan otomatis**, validasi, **Mulai membaca tablet** (kosong → ditolak dengan pesan), tablet melayani peserta, **tukar peserta antar tablet** lalu sesi berikutnya, **tablet kosong otomatis di akhir shift**, tablet `ACTIVE` terkunci, hapus tablet mencabut tautan, hapus subjek ditolak selagi di tablet, otorisasi HTTP |
| `shifts.test.js` | DEC-27: buat shift (2 sesi), jadwal tidak memulai apa pun, **alur shift lengkap** (Mulai shift → sesi 1 dari tablet → sesi 2 manual setelah tukar → shift selesai & tablet kosong), tablet kosong/shift lain berjalan ditolak, Akhiri shift lebih awal, Hapus shift, info shift di Monitoring, HTTP |
| `pvt-web.test.js` | DEC-27/29: protokol PVT-B, ambang klasifikasi (100/355 ms), ringkasan PVT-B (mean 1/RT, slowest/fastest 10%, performance score, timeout = lapse) di server, daftar shift dan ATC terdaftar, **PRE hanya sebelum shift dimulai / POST hanya setelah diakhiri**, simpan PRE/POST (flag, idempoten, COMPLETED ganda ditolak), validasi, hapus shift ikut menghapus PVT, **kode akses PVT** (banyak perangkat bersamaan, ganti kode mencabut semua perangkat, salah kode ditolak dan dibatasi, kedaluwarsa), token perangkat terisolasi dari rute lain, halaman PVT terpisah dari website peserta |
| `fixtures/` | Data contoh (lihat `fixtures/README.md`) |

## Menulis tes baru

1. Gunakan `makeCtx()` dan `runFor(ctx, ms)`; **jangan** memakai `setTimeout` atau jam sistem. Sesi default berdurasi 60 menit; untuk skenario lebih lama pakai `setupTwoParticipants(ctx, { durationMinutes: 120 })`.
2. Untuk aturan jadwal, nyatakan kondisi dengan waktu absolut (`iso(due + 2 * MIN)`), bukan "kira-kira".
3. Rujuk butir CLAUDE.md §10 dalam nama tes bila relevan.
4. `--test-concurrency=1` sengaja dipakai; tes HTTP membuka port sementara.

## Hubungan dengan folder lain

Tes memanggil `../src/` secara langsung (service, `createApp`, `openDatabase`), memakai `../migrations/` lewat `openDatabase`, dan membaca `fixtures/`. Perubahan pada aturan di `../src/services/` wajib disertai pembaruan tes di sini.

> Smoke test video lama (`npm run smoke` di `../../pilot/`) **bukan** bagian dari folder ini. Pada implementasi ini ia belum bisa dijalankan karena instalasi Electron gagal di lingkungan pengembang.
