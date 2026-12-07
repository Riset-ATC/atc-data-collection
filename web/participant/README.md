# web/participant/

Halaman tablet untuk SP-7 (dan KSS bila diaktifkan), dilayani di `/p/`. Aturan jadwal: [`docs/arsitektur_kuesioner.md`](../../docs/arsitektur_kuesioner.md).

| File | Fungsi |
|---|---|
| `index.html` | Kerangka: bar atas, banner pengingat, isi |
| `app.js` | Login token, polling status, layar, pengiriman jawaban |
| `styles.css` | Tata letak tablet landscape |

## Cara kerja

1. **Masuk.** Token dibaca dari `/p/#s=<token>`, disimpan di `localStorage`, lalu dihapus dari URL.
2. **Polling.** `GET /api/participant/me/status` tiap 5 detik. Layar selalu mengikuti status server.
3. **Layar:**
   - menunggu sesi;
   - hitung mundur ke kuesioner berikutnya;
   - kuesioner tersedia (Mulai atau Tunda);
   - ditunda;
   - form;
   - tersimpan;
   - shift selesai.
4. **Pengingat.** Banner di atas halaman, disertai getar untuk kuesioner berkala dan baseline sesi 2 dst. Setelah tampil, halaman mengirim ack ke server.
5. **Simpan.**
   - Satu `Idempotency-Key` per form, sehingga ketuk ganda atau retry tidak menggandakan jawaban.
   - Draf dan kunci disimpan di `sessionStorage`, dan dibuang saat operator di meja berganti.
   - "Tersimpan" hanya muncul setelah server menjawab.

Tablet harus dibiarkan menyala dengan halaman terbuka. Layar yang tidur tidak menerima pengingat.
