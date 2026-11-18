-- DEC-28: akses PVT dengan KODE (perangkat bebas). Perangkat mana pun membuka /pvt/ dan mengetik kode pendek yang tampil
-- di dashboard peneliti; server lalu memberi perangkat itu token sendiri (device_tokens, banyak perangkat bersamaan).
-- Mengganti kode mencabut kode lama dan SEMUA token perangkat yang dibuat dengannya.
-- Kode disimpan apa adanya agar bisa ditampilkan ulang di dashboard (rahasia bersama berumur pendek di Wi-Fi pilot);
-- token perangkat tetap hanya disimpan hash-nya.
CREATE TABLE pvt_access_codes (
  code_id         TEXT PRIMARY KEY,
  code            TEXT NOT NULL,
  created_at_utc  TEXT NOT NULL,
  expires_at_utc  TEXT NOT NULL,
  revoked_at_utc  TEXT
);

ALTER TABLE device_tokens ADD COLUMN access_code_id TEXT REFERENCES pvt_access_codes (code_id);

-- Tautan perangkat PVT model lama (satu tautan, DEC-27) tidak berlaku lagi.
UPDATE device_tokens SET revoked_at_utc = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
  WHERE kind = 'PVT' AND revoked_at_utc IS NULL;
