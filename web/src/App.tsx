import { Navigate, Route, Routes } from 'react-router'
import ActivityPage from './pages/admin/ActivityPage'
import AdminLayout from './pages/admin/AdminLayout'
import LabelingPage from './pages/admin/LabelingPage'
import MonitorPage from './pages/admin/MonitorPage'
import ShiftDetailPage from './pages/admin/ShiftDetailPage'
import ShiftsPage from './pages/admin/ShiftsPage'
import SubjectsPage from './pages/admin/SubjectsPage'
import SystemPage from './pages/admin/SystemPage'
import TabletPvtPage from './pages/admin/TabletPvtPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/admin" replace />} />
      <Route path="/admin" element={<AdminLayout />}>
        <Route index element={<MonitorPage />} />
        <Route path="aktivitas" element={<ActivityPage />} />
        <Route path="pelabelan" element={<LabelingPage />} />
        <Route path="sistem" element={<SystemPage />} />
        <Route path="shift" element={<ShiftsPage />} />
        <Route path="shift/:shiftId" element={<ShiftDetailPage />} />
        <Route path="partisipan" element={<SubjectsPage />} />
        <Route path="kuesioner-pvt" element={<TabletPvtPage />} />
        {/* alamat lama */}
        <Route path="subjek" element={<Navigate to="/admin/partisipan" replace />} />
        <Route path="tablet" element={<Navigate to="/admin/kuesioner-pvt" replace />} />
        <Route path="*" element={<p className="text-muted">Halaman tidak ditemukan.</p>} />
      </Route>
      <Route path="*" element={<Navigate to="/admin" replace />} />
    </Routes>
  )
}
