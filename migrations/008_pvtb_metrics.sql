-- DEC-29: protokol PVT-B (Basner, Mollicone & Dinges 2011). Kolom metrik tambahan agar ikut ekspor CSV.
-- Diisi oleh halaman PVT (pvt-b-web); NULL untuk hasil lama/impor file.
ALTER TABLE pvt_results ADD COLUMN mean_inv_rt REAL;              -- rata-rata 1/RT (1/detik)
ALTER TABLE pvt_results ADD COLUMN slowest10_inv_rt REAL;         -- rata-rata 1/RT pada 10% respons paling lambat
ALTER TABLE pvt_results ADD COLUMN fastest10_rt_ms REAL;          -- rata-rata RT pada 10% respons paling cepat
ALTER TABLE pvt_results ADD COLUMN timeouts INTEGER;              -- tidak merespons 30 dtk (sudah termasuk dalam lapses)
ALTER TABLE pvt_results ADD COLUMN performance_score REAL;        -- 100% − (lapses + false starts) / (stimulus valid + false starts)
