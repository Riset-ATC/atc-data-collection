import PvtAccessCard from '../../components/PvtAccessCard'
import TabletLinks from '../../components/TabletLinks'
import { useAdmin } from './AdminLayout'

// Layar Tablet & PVT (arsitektur §16): tautan tablet per meja, status online, dan kode akses PVT.
export default function TabletPvtPage() {
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  return (
    <>
      <TabletLinks timeZone={tz} />
      <PvtAccessCard timeZone={tz} />
    </>
  )
}
