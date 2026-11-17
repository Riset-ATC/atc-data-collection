'use strict';

/*
 * Label instrumen. Teks bahasa Inggris mengikuti deskriptor KSS (Åkerstedt & Gillberg, 1990) dan
 * Samn-Perelli 7-point fatigue scale (Samn & Perelli, 1982) sebagaimana umum dikutip.
 * Teks bahasa Indonesia adalah TERJEMAHAN KERJA dan WAJIB diverifikasi peneliti terhadap versi
 * instrumen/terjemahan tervalidasi yang dipakai dalam protokol sebelum pengambilan data sungguhan.
 */
window.INSTRUMENTS = Object.freeze({
  translationStatus: 'TERJEMAHAN KERJA — belum diverifikasi peneliti',
  kss: {
    key: 'kss_score',
    title: 'KSS — Tingkat kantuk',
    question: 'Seberapa mengantuk Anda selama 5 menit terakhir?',
    options: [
      { value: 1, id: 'Sangat waspada sekali', en: 'Extremely alert' },
      { value: 2, id: 'Sangat waspada', en: 'Very alert' },
      { value: 3, id: 'Waspada', en: 'Alert' },
      { value: 4, id: 'Cukup waspada', en: 'Rather alert' },
      { value: 5, id: 'Tidak waspada, tidak juga mengantuk', en: 'Neither alert nor sleepy' },
      { value: 6, id: 'Ada tanda-tanda mengantuk', en: 'Some signs of sleepiness' },
      { value: 7, id: 'Mengantuk, tetapi tidak perlu usaha untuk tetap terjaga', en: 'Sleepy, but no effort to keep awake' },
      { value: 8, id: 'Mengantuk, perlu sedikit usaha untuk tetap terjaga', en: 'Sleepy, some effort to keep awake' },
      { value: 9, id: 'Sangat mengantuk, harus berusaha keras melawan kantuk', en: 'Very sleepy, great effort to keep awake, fighting sleep' }
    ]
  },
  sp7: {
    key: 'sp7_score',
    title: 'SP-7 — Tingkat kelelahan (Samn-Perelli)',
    question: 'Pilih pernyataan yang paling menggambarkan kondisi Anda saat ini.',
    options: [
      { value: 1, id: 'Sepenuhnya waspada, terjaga penuh', en: 'Fully alert, wide awake' },
      { value: 2, id: 'Sangat segar dan responsif, tetapi tidak di puncak', en: 'Very lively, responsive, but not at peak' },
      { value: 3, id: 'Baik, cukup segar', en: 'Okay, somewhat fresh' },
      { value: 4, id: 'Sedikit lelah, kurang segar', en: 'A little tired, less than fresh' },
      { value: 5, id: 'Cukup lelah, menurun', en: 'Moderately tired, let down' },
      { value: 6, id: 'Sangat lelah, sangat sulit berkonsentrasi', en: 'Extremely tired, very difficult to concentrate' },
      { value: 7, id: 'Benar-benar kelelahan, tidak mampu berfungsi efektif', en: 'Completely exhausted, unable to function effectively' }
    ]
  }
});
