# web/shared/fonts/

Font untuk halaman tablet (`/p/`) dan PVT (`/pvt/`), dimuat lewat `@font-face` di [`../tokens.css`](../tokens.css). Disimpan lokal karena tablet tidak selalu punya akses internet.

| File | Font | Dipakai untuk |
|---|---|---|
| `inter.woff2` | Inter variable (berat 100–900), subset latin | Teks, tombol, angka |
| `sora.woff2` | Sora variable (berat 100–800), subset latin | Jam besar dan judul |
| `OFL-inter.txt`, `OFL-sora.txt` | Lisensi SIL Open Font License 1.1 | Wajib ikut bila font disebarkan |

Dashboard admin tidak memakai folder ini; fontnya dari paket `@fontsource-variable` di `web/package.json`.

Bila mengganti font, pastikan subsetnya tetap memuat huruf Indonesia dan tanda baca yang dipakai (mis. `–`, `·`, `…`), lalu periksa tampilan tablet dengan `tools/ux/screens.mjs`.
