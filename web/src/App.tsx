import { Navigate, Route, Routes } from 'react-router'
import AdminHome from './pages/admin/AdminHome'
import AdminLayout from './pages/admin/AdminLayout'
import ShiftDetailPage from './pages/admin/ShiftDetailPage'
import ShiftsPage from './pages/admin/ShiftsPage'
import SubjectsPage from './pages/admin/SubjectsPage'
import TabletPlaceholder from './pages/tablet/TabletPlaceholder'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/admin" replace />} />
      <Route path="/admin" element={<AdminLayout />}>
        <Route index element={<AdminHome />} />
        <Route path="shift" element={<ShiftsPage />} />
        <Route path="shift/:shiftId" element={<ShiftDetailPage />} />
        <Route path="subjek" element={<SubjectsPage />} />
        <Route path="*" element={<p>Halaman tidak ditemukan.</p>} />
      </Route>
      {/* Placeholder lama; halaman tablet/PVT dari branch kuesioner disajikan di /p/ dan /pvt/ (K1–K2). */}
      <Route path="/tablet/*" element={<TabletPlaceholder />} />
      <Route path="*" element={<p className="page">Halaman tidak ditemukan.</p>} />
    </Routes>
  )
}
