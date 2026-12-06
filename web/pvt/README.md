# web/pvt/

Halaman PVT-B untuk sebelum dan sesudah shift, dilayani di `/pvt/`. Aturan dan protokol: [`docs/arsitektur_kuesioner.md`](../../docs/arsitektur_kuesioner.md) §3.

| File | Fungsi |
|---|---|
| `index.html` | Kerangka halaman |
| `app.js` | Kode akses, daftar shift dan ATC, instruksi, tes, simpan hasil |
| `engine.js` | Mesin tes (`window.PVTEngine.run`): stimulus, ISI acak, respons, false start, timeout |
| `styles.css` | Tata letak, termasuk portrait di HP |

## Alur

1. Masukkan kode PVT dari dashboard. Setiap perangkat mendapat token sendiri, sehingga beberapa perangkat dapat dipakai bersamaan.
2. Halaman:

   | Hash | Halaman |
   |---|---|
   | `#/` | Daftar shift dan tombol latihan |
   | `#/shift/<shift_id>` | Daftar ATC pada shift |
   | `#/shift/<shift_id>/peserta/<subject_id>` | PVT awal / akhir |
   | `#/simulasi` | Latihan, hasil tidak disimpan |

3. Selama tes, halaman masuk layar penuh dan mengunci orientasi bila perangkat mendukung.
4. Hasil yang gagal terkirim disimpan di `localStorage`, lalu dikirim ulang otomatis (idempoten per `pvt_run_id`).

## Pengukuran

- RT diukur dengan `performance.now()`. Onset = frame `requestAnimationFrame` yang menampilkan stimulus, sehingga RT dapat lebih besar ± satu frame.
- Server menghitung ulang klasifikasi dan ringkasan. Klasifikasi di browser hanya untuk umpan balik.
- Latensi layar sentuh tidak diukur. Pakai perangkat yang sama untuk PVT awal dan akhir bila memungkinkan.
