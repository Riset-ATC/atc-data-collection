# web/ — Frontend (statis, tanpa build)

Dua aplikasi web berupa HTML/CSS/JavaScript biasa. **Tidak ada bundler, framework, atau `npm install`.** Semua dilayani oleh `../src/app.js` sebagai file statis.

| Folder | Pengguna | Alamat | README |
|---|---|---|---|
| `participant/` | Operator ATC (HP/tablet) | `/p/` lewat tautan tablet `/p/#s=<token>` (disarankan) atau tautan per orang `/p/#t=<token>` | `participant/README.md` |
| `researcher/` | Peneliti (laptop) | `/researcher/` (navbar: Monitoring, Peserta, Tablet, Sesi) | `researcher/README.md` |
| `pvt/` | Operator ATC (perangkat PVT) | `/pvt/` di perangkat apa pun + **kode PVT** dari dashboard (DEC-28) | `pvt/README.md` |
| `shared/` | Semua | `/shared/` | `shared/README.md` |

## Batasan yang dijaga

- **Website peserta kuesioner tidak memuat PVT** (`/p/`). Tes PVT hanya di `/pvt/` dengan rute API dan token sendiri (DEC-27); kuesioner tidak bergantung padanya. `../tests/http.test.js` dan `../tests/pvt-web.test.js` memeriksa ini.
- Situs peserta hanya dapat memuat `participant/` dan `shared/`. File lain, termasuk `researcher/`, kode backend, DB, dan folder rekaman, tidak terjangkau; `app.js` menolak path traversal (diuji).
- Semua teks data masuk lewat `textContent` (helper `Q.h`), bukan `innerHTML`, untuk mencegah XSS. CSP `default-src 'self'` melarang skrip dan gaya inline dari luar.
- Frontend **tidak menentukan jadwal**. Countdown hanya tampilan; sumber kebenaran adalah status dari server (polling).
- Tampilan waktu WIB (`Asia/Jakarta`); data disimpan UTC.

## Hubungan dengan folder lain

- Berbicara hanya dengan API di `../src/app.js` (peserta: `/api/participant/...`; peneliti: `/api/...` dengan Bearer key). Tidak pernah membaca DB langsung.
- Respons berasal dari `../src/services/` (misalnya `assessments.participantStatus` dan `reporting.sessionStatus`).
