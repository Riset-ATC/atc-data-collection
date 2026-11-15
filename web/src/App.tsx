import { Navigate, Route, Routes } from 'react-router'
import AdminHome from './pages/admin/AdminHome'
import TabletPlaceholder from './pages/tablet/TabletPlaceholder'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/admin" replace />} />
      <Route path="/admin/*" element={<AdminHome />} />
      {/* Disiapkan untuk KSS (bukan Fase 1). */}
      <Route path="/tablet/*" element={<TabletPlaceholder />} />
      <Route path="*" element={<p className="page">Halaman tidak ditemukan.</p>} />
    </Routes>
  )
}
