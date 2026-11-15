import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Mode pengembangan (arsitektur §17.4): tanpa Caddy, Vite mem-proxy
//   /api  -> FastAPI  (127.0.0.1:8000)
//   /live -> MediaMTX WebRTC/WHEP (127.0.0.1:8889), dipakai mulai C2/C8
// Di produksi, peran ini diambil Caddy (satu origin HTTPS).
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/live': {
        target: 'http://127.0.0.1:8889',
        rewrite: (path) => path.replace(/^\/live/, ''),
      },
    },
  },
})
