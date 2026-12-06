# web/

Semua tampilan di browser.

| Folder | Isi | Dilayani di | Build |
|---|---|---|---|
| `src/` | Dashboard admin (React 19, TypeScript, Tailwind CSS 4) | `/admin` | Vite ke `dist/` |
| [`participant/`](participant/README.md) | Halaman tablet SP-7/KSS | `/p/` | Tanpa build |
| [`pvt/`](pvt/README.md) | Halaman PVT-B | `/pvt/` | Tanpa build |
| [`shared/`](shared/README.md) | Kode, token warna, dan font bersama tablet dan PVT | `/shared/` | Tanpa build |

```bash
npm install
npm run dev          # http://127.0.0.1:5173/admin, butuh FastAPI di :8000
npm run build        # typecheck + build ke dist/
```

Vite meneruskan `/api`, `/p`, `/pvt`, dan `/shared` ke FastAPI, serta `/live` ke WHEP MediaMTX (`:8889`). Di server, Caddy melayani `dist/` dengan rute yang sama, sehingga kode tidak membedakan dev dan produksi.

## Dashboard admin (`src/`)

| Path | Isi |
|---|---|
| `App.tsx` | Rute `/admin/*` |
| `pages/admin/AdminLayout.tsx` | Login, bar atas (REC, jam server, disk, MediaMTX), sidebar |
| `pages/admin/MonitorPage.tsx` | **Rekaman**: ringkasan shift, aksi, kamera per meja |
| `pages/admin/ActivityPage.tsx` | **Aktivitas**: tablet, kuesioner, PVT 24 jam, event log |
| `pages/admin/SystemPage.tsx` | **Sistem**: server, penyimpanan, grafik FPS/CPU/RAM, MediaMTX |
| `pages/admin/ShiftsPage.tsx`, `ShiftDetailPage.tsx` | **Atur Shift**: buat shift, daftar, detail, Ekspor Excel, manifest |
| `pages/admin/SubjectsPage.tsx` | **Partisipan** |
| `pages/admin/TabletPvtPage.tsx` | **Kuisioner dan PVT**: QR tablet per meja, kode PVT |
| `components/ui/` | Komponen dasar: Button, Card, Pill, Segmented, Select, Input, Metric, Notice, PageHeader, tabel |
| `components/` | Komponen fitur: live view, meter mic, grafik, kontrol shift, QR |
| `lib/api.ts` | Klien API dan tipe respons |
| `lib/whep.ts`, `lib/time.ts`, `lib/useServerClock.ts` | Live view WHEP, sinkronisasi jam server |
| `lib/format.ts`, `lib/events.ts`, `lib/questionnaire.ts` | Format waktu `ATC_DISPLAY_TZ` dan label berbahasa Indonesia |
| `styles.css` | Token warna dan font di `@theme` Tailwind |

Catatan:
- Semua waktu dari server dalam UTC, ditampilkan di zona `ATC_DISPLAY_TZ`. Jam di layar memakai jam server, bukan jam laptop.
- Live view hanya menonton. Putus atau sambung ulang tidak memengaruhi rekaman.
- QR tablet dibuat di browser, sehingga token tablet tidak dikirim ke layanan luar.
- Font admin (Inter, Sora) dari paket `@fontsource-variable`. Tablet dan PVT memakai salinan di `shared/fonts/`.
