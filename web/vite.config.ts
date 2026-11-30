import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      // Halaman tablet & PVT (K1–K2) disajikan FastAPI; tautan tablet: /p/#s=<token>
      '/p': 'http://127.0.0.1:8000',
      '/pvt': 'http://127.0.0.1:8000',
      // Halaman tablet memuat /shared/* dari FastAPI; dashboard mengimpor ../shared/tokens.css sebagai modul
      // (permintaan "script" dari Vite) — yang itu dilayani Vite sendiri, bukan diteruskan.
      '/shared': {
        target: 'http://127.0.0.1:8000',
        bypass: (req) => (req.headers['sec-fetch-dest'] === 'script' ? req.url : undefined),
      },
      '/live': {
        target: 'http://127.0.0.1:8889',
        rewrite: (path) => path.replace(/^\/live/, ''),
      },
    },
  },
})
