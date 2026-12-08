# Menjalankan Sistem End to End (Laptop Windows)

Dari pemasangan sampai data diekspor, termasuk pelabelan mata. Untuk server produksi Fedora lihat [`deploy_fedora.md`](deploy_fedora.md).

Semua perintah memakai **PowerShell**, dimulai dari **akar repo** (mis. `E:\Riset-ATC\atc-data-collection`).

## 1. Yang dibutuhkan

| Kebutuhan | Keterangan |
|---|---|
| **2 kamera wajah** | Satu per meja, mis. kamera laptop + 1 webcam USB. Tanpa keduanya shift tidak bisa dimulai |
| Kamera atas | Opsional, satu per meja |
| Mikrofon | Opsional; dipasangkan dengan kamera wajah |
| Python ≥ 3.12, Node.js ≥ 20.19 | Cek dengan `python --version` dan `node --version` |
| FFmpeg dengan `libx264` | `winget install Gyan.FFmpeg`, lalu buka terminal baru |
| Disk kosong ≥ 20 GB | Batas `ATC_MIN_FREE_DISK_GB`. Rekaman ≈ 1,8 GB per jam per kamera |

## 2. Pemasangan (sekali saja)

### 2.1 Konfigurasi

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -c "import secrets; print(secrets.token_urlsafe(48))"
notepad .env
```

Tempel hasil perintah kedua ke `ATC_SECRET_KEY=`. Jangan biarkan baris lain berisi kosong setelah `=` bila di `.env.example` ada nilainya.

### 2.2 Backend, database, akun admin

```powershell
cd server
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe -m app.cli set-admin-password
cd ..
```

Username bawaan `admin`. Sandi minimal 8 karakter dan tidak tampil saat diketik.

### 2.3 MediaMTX dan dashboard

```powershell
server\.venv\Scripts\python.exe tools\fetch_mediamtx.py
cd web
npm install
cd ..
```

### 2.4 Pelabelan mata (opsional)

```powershell
cd server
.venv\Scripts\python.exe -m venv .venv-labeling
.venv-labeling\Scripts\python.exe -m pip install -r requirements-labeling.txt
.venv-labeling\Scripts\python.exe ..\tools\fetch_face_landmarker.py
cd ..
```

> **Privasi:** MediaPipe tidak mengirim gambar, tetapi mengirim metrik pemakaian ke Google. Di server Fedora jaringan proses ini diblokir; di laptop **tidak**. Pertimbangkan sebelum dipakai pada subjek penelitian. Detail: [`pelabelan_mata.md`](pelabelan_mata.md).

## 3. Menjalankan (setiap kali)

Buka **4 terminal**, masing-masing di akar repo. Biarkan semuanya terbuka.

**Terminal 1: API**

```powershell
cd server
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2: MediaMTX (kamera)**

```powershell
bin\mediamtx\v1.21.3\mediamtx.exe deploy\mediamtx.windows.yml
```

Pakai `mediamtx.windows.yml` untuk kamera asli. `mediamtx.dev.yml` hanya menampilkan kamera virtual. Bila Windows Firewall bertanya, izinkan untuk jaringan privat saja.

**Terminal 3: dashboard**

```powershell
cd web
npm run dev
```

**Terminal 4: pelabelan mata (opsional)**

```powershell
cd server
.venv-labeling\Scripts\python.exe -m app.labeling run
```

Buka <http://127.0.0.1:5173/admin> dan login.

> Bila muncul `FFmpeg tidak ditemukan` padahal sudah dipasang, terminal masih memakai PATH lama. Jalankan baris ini di terminal 1 dan 2 sebelum perintahnya, atau restart laptop:
> ```powershell
> $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
> ```

## 4. Alur pengambilan data

### Sebelum shift

1. **Rekaman:** pilih kamera dan mikrofon di kartu tiap meja, lalu **Simpan**. Gambar muncul sekitar 10 detik kemudian. Cek meter mic bergerak saat berbicara.
2. **Partisipan:** buat minimal 2 ID. Jangan memakai nama asli.
3. **Atur Shift:** isi label, pilih partisipan sesi 1 untuk tiap meja, lalu **Buat shift**.
4. **Kuisioner dan PVT:**
   - **Buat tautan** untuk tiap meja. Di laptop, buka tautan Meja 1 di jendela biasa dan Meja 2 di jendela Incognito (atau browser lain), karena satu profil browser hanya mengingat satu meja.
   - **Buat kode PVT**, buka <http://127.0.0.1:5173/pvt/>, masukkan kodenya.
5. **PVT awal** untuk kedua operator, sebelum shift dimulai.
6. **Pelabelan Mata → kalibrasi** (terminal 4 harus jalan). Lakukan untuk **setiap partisipan di setiap meja** (4 baris), karena operator bertukar meja:
   - **1. Rekam terbuka:** subjek melihat layar dengan mata terbuka wajar (jeda 3 detik, rekam 10 detik).
   - **2. Rekam terpejam:** subjek memejamkan mata (jeda 3 detik, rekam 5 detik), lalu beri tahu saat boleh membuka.
   - Status **Siap** berarti berhasil. Kalibrasi berlaku 24 jam.

### Selama shift

7. **Rekaman → Mulai shift.** Sesi 1 dimulai saat segmen pertama tiba, lalu tablet menampilkan kuesioner awal.
8. Operator mengisi **SP-7** di tablet (awal sesi, lalu tiap 15 menit).
9. Label mata muncul setelah ± 60 detik, lalu tiap 10 detik, di bawah gambar kamera. Tersembunyi secara bawaan; klik **Tampilkan label**. **Jangan perlihatkan kepada subjek sebelum SP-7 diisi.**
10. Saat operator bertukar meja: **Ganti ke sesi 2** → **Ya, mulai sesi 2**.

### Setelah shift

11. **Hentikan Shift** → **Ya, hentikan rekaman**.
12. **PVT akhir** untuk kedua operator.
13. **Atur Shift** → detail shift → **Ekspor Excel**. Simpan file di folder rekaman shift agar kolom File bisa membuka videonya.
14. Opsional, ekspor data pelabelan lengkap (ganti `SH-XXXXXXXX` dengan ID shift):
    ```powershell
    cd server
    .venv-labeling\Scripts\python.exe -m app.labeling export --shift SH-XXXXXXXX
    ```
    Bila terminal 4 tidak jalan saat merekam, hitung label dari video lebih dulu: `... -m app.labeling process-recordings --shift SH-XXXXXXXX`.

## 5. Arti label

Label gabungan hanya dibuat untuk window yang berakhir paling lama **10 detik sebelum SP-7 disimpan**; window lain berstatus menunggu SP-7.

| PERCLOS (60 detik) | SP-7 | Label |
|---|---|---|
| > 30% | 5–7 | Fatigue |
| ≤ 30% | 1–3 | Non-fatigue |
| Tidak sejalan, atau SP-7 = 4 | | Uncertain |
| Wajah/mata sering tak terbaca | | Data tidak cukup |
| Belum dikalibrasi | | Perlu kalibrasi |

Label ini label awal untuk dataset, bukan diagnosis.

## 6. Lokasi data

| Data | Lokasi |
|---|---|
| Video dan `manifest.json` | `var\recordings\` (satu folder per shift) |
| Database (shift, SP-7, PVT, label) | `var\data\atc.sqlite3` |
| Data mata per frame | `var\labeling\` |
| Pilihan kamera | `var\camera-devices.env` |

Folder `var\` diabaikan git. Cadangkan sendiri bila berisi data penelitian.

## 7. Mematikan

Pastikan shift sudah dihentikan, lalu `Ctrl+C` di terminal 4, 3, 2, dan 1. Lampu kamera mati setelah terminal 2 berhenti.

## 8. Uji coba cepat

Isi `ATC_TEST_MODE=true` (dan bila perlu `ATC_PVT_TEST_DURATION_S=15`) di `.env`, lalu restart terminal 1. Form buat shift menampilkan durasi sesi dan batas shift yang bisa dipersingkat. Data dari shift seperti ini bertanda **MODE UJI**. Kembalikan ke `false` sebelum pengambilan data asli.

Untuk langsung melihat label gabungan: tunggu **lebih dari 70 detik** setelah merekam, baru simpan kuesioner awal di tablet. Mode uji tidak menghilangkan syarat dua kamera wajah.

## 9. Masalah umum

| Gejala | Penyebab dan solusi |
|---|---|
| `FFmpeg tidak ditemukan` | Lihat catatan PATH di bagian 3, atau isi `ATC_FFMPEG_BIN` di `.env` |
| `kamera belum dipilih di dashboard` (berulang) | Normal untuk posisi kamera yang tidak dipakai |
| Daftar kamera kosong | FFmpeg tidak terbaca oleh API, atau izin kamera/mikrofon aplikasi desktop mati di *Settings → Privacy & security* |
| `gagal dibuka; mencoba mode bawaan kamera` terus berulang | Baca pesan FFmpeg di atasnya. Periksa kamera tidak sedang dipakai aplikasi lain (Zoom, Teams, Camera) |
| `no such table` | Jalankan `alembic upgrade head` (bagian 2.2) |
| Error `validation error for Settings` | Ada baris di `.env` yang kosong atau salah isi; nama barisnya tertulis di pesan |
| Lupa sandi admin | `.venv\Scripts\python.exe -m app.cli set-admin-password` dari folder `server` |
| **Mulai shift** abu-abu: kamera wajah belum tersedia | Meja yang disebut belum punya kamera aktif |
| `Proses pelabelan tidak aktif` | Terminal 4 belum jalan |
| `Menunggu rekaman dimulai` | Normal sebelum **Mulai shift** |
| `Mata belum dikalibrasi` | Kalibrasi partisipan tersebut di meja itu (langkah 6) |
