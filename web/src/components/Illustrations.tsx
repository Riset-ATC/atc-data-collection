// Ilustrasi halaman login (redesign 4/12). Digambar sendiri sebagai SVG garis/siluet — gambar tower di Figma
// berasal dari stok bertanda air, jadi tidak dipakai. Warna mengikuti token (ink + brand oranye).

export function PlaneArt({ className }: { className?: string }) {
  return (
    <svg viewBox="180 -36 540 300" className={className} aria-hidden="true" overflow="visible">
      {/* jejak terbang: garis putus-putus oranye brand */}
      <path d="M150 290 C 250 250, 330 200, 400 140" fill="none" stroke="var(--color-brand)" strokeWidth="3" strokeDasharray="2 14" strokeLinecap="round" />
      <g transform="translate(560 66) rotate(-24) scale(1.15)" fill="var(--color-ink)">
        {/* badan */}
        <path d="M-150 -9 C -120 -14 40 -14 78 -12 C 104 -11 122 -6 128 0 C 122 6 104 11 78 12 C 40 14 -120 14 -150 9 Z" />
        {/* sayap */}
        <path d="M-6 -12 L -58 -104 L -36 -106 L 42 -12 Z" />
        <path d="M-6 12 L -58 104 L -36 106 L 42 12 Z" />
        {/* ekor */}
        <path d="M-132 -8 L -160 -50 L -146 -51 L -106 -9 Z" />
        <path d="M-132 8 L -160 50 L -146 51 L -106 9 Z" />
        {/* mesin */}
        <rect x="-30" y="-58" width="34" height="11" rx="5" />
        <rect x="-30" y="47" width="34" height="11" rx="5" />
      </g>
    </svg>
  )
}

export function TowerArt({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 260 420" className={className} aria-hidden="true" fill="none" stroke="var(--color-ink)" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round">
      {/* antena */}
      <path d="M130 8 V 52" />
      <path d="M104 26 V 54 M156 22 V 54" />
      {/* atap */}
      <path d="M70 62 H 190 L 176 52 H 84 Z" fill="var(--color-ink)" />
      {/* kabin kaca (miring keluar) */}
      <path d="M58 70 H 202 L 222 128 H 38 Z" />
      <path d="M78 70 L 66 128 M104 70 L 98 128 M130 70 V 128 M156 70 L 162 128 M182 70 L 194 128" />
      {/* balkon */}
      <path d="M44 128 H 216 V 142 H 44 Z" fill="var(--color-ink)" />
      {/* leher menyempit */}
      <path d="M70 142 C 80 170, 96 180, 104 196 H 156 C 164 180, 180 170, 190 142" />
      {/* menara */}
      <path d="M104 196 L 96 412 M156 196 L 164 412" />
      <path d="M100 250 H 160 M98 310 H 162 M97 370 H 163" />
      {/* jendela kecil */}
      <path d="M124 220 V 236 M136 220 V 236 M124 276 V 292 M136 276 V 292" />
      <path d="M72 412 H 188" />
    </svg>
  )
}
