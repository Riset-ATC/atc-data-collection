# web/shared/

Kode bersama halaman tablet dan PVT, dilayani di `/shared/`. Folder ini dapat dibaca siapa pun, sehingga jangan menyimpan rahasia di sini.

| File | Fungsi |
|---|---|
| `common.js` | `window.Q`: `h()` pembuat elemen (teks lewat `textContent`), `wib()` format jam WIB, `serverOffset()` selisih jam server, `randomKey()` kunci acak |
| `instruments.js` | `window.INSTRUMENTS`: teks dan label KSS (1–9) dan SP-7 (1–7) |
| `tokens.css` | Warna, font, tombol, tata letak dasar, dan mode gelap |
| [`fonts/`](fonts/README.md) | Inter dan Sora (subset latin, lisensi OFL) |

Rentang skor di `instruments.js` harus sama dengan validasi server di `server/app/services/questionnaire.py`. Mengubah label tidak mengubah skor yang disimpan, tetapi memengaruhi cara operator memahami skala.
