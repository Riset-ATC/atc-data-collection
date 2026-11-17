# web/ — Frontend (statis, tanpa build)

Dua aplikasi web berupa HTML/CSS/JavaScript biasa. **Tidak ada bundler, framework, atau `npm install`.** Semua dilayani oleh `../src/app.js` sebagai file statis.

| Folder | Pengguna | Alamat | README |
|---|---|---|---|
| `participant/` | Operator ATC (HP/tablet) | `/p/` lewat tautan tablet `/p/#s=<token>` (disarankan) atau tautan per orang `/p/#t=<token>` | `participant/README.md` |
| `researcher/` | Peneliti (laptop) | `/researcher/` (navbar: Monitoring, Peserta, Tablet, Sesi) | `researcher/README.md` |
| `shared/` | Keduanya | `/shared/` | `shared/README.md` |

## Batasan yang dijaga

- **Tidak ada modul atau rute PVT** di frontend (DEC-21). Tes `../tests/http.test.js` memeriksa ini.
- Situs peserta hanya dapat memuat `participant/` dan `shared/`. File lain, termasuk `researcher/`, kode backend, DB, dan folder rekaman, tidak terjangkau; `app.js` menolak path traversal (diuji).
- Semua teks data masuk lewat `textContent` (helper `Q.h`), bukan `innerHTML`, untuk mencegah XSS. CSP `default-src 'self'` melarang skrip dan gaya inline dari luar.
- Frontend **tidak menentukan jadwal**. Countdown hanya tampilan; sumber kebenaran adalah status dari server (polling).
- Tampilan waktu WIB (`Asia/Jakarta`); data disimpan UTC.

## Hubungan dengan folder lain

- Berbicara hanya dengan API di `../src/app.js` (peserta: `/api/participant/...`; peneliti: `/api/...` dengan Bearer key). Tidak pernah membaca DB langsung.
- Respons berasal dari `../src/services/` (misalnya `assessments.participantStatus` dan `reporting.sessionStatus`).
