import PvtAccessCard from '../../components/PvtAccessCard'
import TabletLinks from '../../components/TabletLinks'
import { PageHeader } from '../../components/ui'
import { useAdmin } from './AdminLayout'

// Kuisioner dan PVT (redesign 4/12): tautan tablet per meja (QR) dan kode akses PVT.
export default function TabletPvtPage() {
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  return (
    <>
      <PageHeader title="Kuisioner dan PVT" sub="Sambungkan tablet SP-7 tiap meja dan atur kode akses PVT." />
      <div className="flex flex-col gap-8">
        <TabletLinks timeZone={tz} />
        <PvtAccessCard timeZone={tz} />
      </div>
    </>
  )
}
