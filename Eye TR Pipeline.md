# ATC Fatigue Detection — Automatic Labeling Pipeline

## Objective

Menggunakan MediaPipe untuk menghitung Maximum Continuous
Eye Closure Duration (MCECD) sebagai dasar pemberian
label kasar (weak labeling) kondisi fatigue pada ATC.

## Pipeline

1. **Input Kamera ATC**
   - Frame rate: 30 FPS.
   - Input berupa video atau live camera stream.

2. **MediaPipe Face Landmarker**
   - Mendeteksi wajah narasumber.
   - Mengekstraksi koordinat facial landmarks,
     khususnya landmark pada area mata.

3. **Eye Aspect Ratio (EAR)**
   - Menghitung EAR berdasarkan koordinat landmark mata.
   - Menentukan kondisi mata pada setiap frame:
     - OPEN: mata terbuka.
     - CLOSED: mata tertutup.
   - Threshold EAR perlu dikalibrasi.

4. **Time Window**
   - Durasi window: 40 detik.
   - Jumlah frame per window: 1.200 frame pada 30 FPS.

5. **MCECD Calculation**
   - Menghitung durasi setiap penutupan mata secara
     berturut-turut dalam satu window.
   - Mengambil durasi penutupan mata terpanjang.

   Formula:

   MCECD = max(consecutive_closed_frames) / FPS

   Gunakan timestamp aktual apabila FPS tidak konstan
   atau terdapat frame drop.

6. **Automatic Labeling**
   - Threshold MCECD: 0.3 detik.
   - Jika MCECD > 0.3 detik:
     - Label: 1 (FATIGUE).
   - Jika MCECD <= 0.3 detik:
     - Label: 0 (NO_FATIGUE).

## Pipeline Flow

Input Camera (30 FPS)
        |
        v
MediaPipe Face Landmarker
        |
        v
Eye Aspect Ratio (EAR)
        |
        v
Eye State Detection (OPEN / CLOSED)
        |
        v
Time Window (40 seconds)
        |
        v
MCECD Calculation
        |
        v
Is MCECD > 0.3 seconds?
        |
        +-- YES --> FATIGUE (Label = 1)
        |
        +-- NO  --> NO_FATIGUE (Label = 0)

## Technical Notes

- Gunakan CPU sebagai inference device terlebih dahulu.
- Target processing rate adalah 30 FPS.
- Frame yang gagal mendeteksi mata tidak boleh
  langsung dianggap sebagai mata tertutup.
- Label yang dihasilkan merupakan weak label,
  bukan ground truth fatigue.
- Threshold EAR MediaPipe perlu dikalibrasi karena
  metode pengukurannya berbeda dengan paper referensi.

## Reference

Xu et al. (2024). Analyzing Multi-Mode Fatigue
Information from Speech and Gaze Data from
Air Traffic Controllers.

Aerospace, 11(1), 15.
Section 3.3 — Experiments on Eye-Fatigue Characteristics.

DOI: https://doi.org/10.3390/aerospace11010015