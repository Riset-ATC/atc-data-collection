# web/shared/ — Kode bersama frontend

Dilayani di `/shared/` dan dimuat oleh halaman peserta maupun peneliti.

## File

| File | Fungsi |
|---|---|
| `common.js` | Mendefinisikan `window.Q` dengan: `Q.h(tag, attrs, ...children)` pembuat elemen DOM (teks dimasukkan lewat `textContent`, bukan `innerHTML`, untuk mencegah XSS); `Q.wib(iso, withDate)` format waktu WIB; `Q.duration(ms)` format hitung mundur; `Q.serverOffset(serverIso)` selisih waktu server dikurangi jam perangkat dalam milidetik (ditambahkan ke `Date.now()` agar countdown mengikuti jam server); `Q.randomKey()` kunci acak (idempotency); `Q.slotLabel(code)` mengubah `TABLET-3` menjadi "Tablet 3" |
| `instruments.js` | Mendefinisikan `window.INSTRUMENTS`: judul, pertanyaan, dan label KSS (1–9) dan SP-7 (1–7) dalam bahasa Indonesia dan Inggris |

## Penting: label instrumen

Teks bahasa Inggris mengikuti deskriptor KSS (Åkerstedt & Gillberg, 1990) dan Samn-Perelli (1982) sebagaimana umum dikutip. Teks bahasa Indonesia adalah **TERJEMAHAN KERJA** (`translationStatus` di file) dan **wajib diverifikasi peneliti** terhadap versi instrumen yang dipakai sebelum pengambilan data sungguhan. Mengubah label tidak mengubah skor yang disimpan (angka 1–9 / 1–7), tetapi memengaruhi cara peserta memahami skala.

## Hubungan dengan folder lain

- Dimuat oleh `../participant/index.html` dan `../researcher/index.html` (`<script src="/shared/…">`).
- Rentang nilai di `instruments.js` harus selaras dengan validasi server di `../../src/services/assessments.js` dan `CHECK` skor di `../../migrations/001_init.sql` (KSS 1–9, SP-7 1–7).
- Tidak ada kode khusus peneliti atau peserta di sini; jangan menaruh rahasia karena folder ini bisa dibaca peserta.
