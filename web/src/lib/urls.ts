// Alamat halaman tablet & PVT untuk QR/tautan (keputusan 21/11, opsi A): tablet/HP membuka lewat
// HTTP biasa agar tidak perlu memasang root CA. Dashboard admin tetap HTTPS; di produksi Caddy
// melayani HTTP hanya untuk /p/, /pvt/, /shared/ dan API-nya. Di dev (http://localhost:5173) apa adanya.
export function deviceOrigin(): string {
  const { protocol, hostname, origin } = window.location
  return protocol === 'https:' ? `http://${hostname}` : origin
}
