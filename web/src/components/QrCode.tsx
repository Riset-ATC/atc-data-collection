import QRCode from 'qrcode'
import { useEffect, useState } from 'react'

// QR code dibuat di browser admin (tanpa layanan luar), sehingga token tablet tidak keluar dari jaringan lokal.
// Latar putih + margin agar mudah dipindai kamera tablet.
export default function QrCode({ text, size = 240 }: { text: string; size?: number }) {
  const [src, setSrc] = useState<string | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    let alive = true
    QRCode.toDataURL(text, { width: size, margin: 2, errorCorrectionLevel: 'M', color: { dark: '#000000', light: '#ffffff' } })
      .then((url) => alive && setSrc(url))
      .catch(() => alive && setError(true))
    return () => {
      alive = false
    }
  }, [text, size])

  if (error) return <p className="text-sm font-medium text-warn">QR gagal dibuat; pakai tautan di bawah.</p>
  return src ? (
    <img className="block rounded-[8px] border border-line bg-white" src={src} width={size} height={size} alt="QR code tautan tablet" />
  ) : (
    <div className="rounded-[8px] bg-sunken" style={{ width: size, height: size }} />
  )
}
