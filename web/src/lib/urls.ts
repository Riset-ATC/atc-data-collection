// Tablet dan HP membuka halaman lewat HTTP agar tidak perlu memasang root CA
export function deviceOrigin(): string {
  const { protocol, hostname, origin } = window.location
  return protocol === 'https:' ? `http://${hostname}` : origin
}
