import { RefreshCw } from 'lucide-react'
import LinkedInCampaignTable from '../../components/linkedin/LinkedInCampaignTable'
import LinkedInStatsCards from '../../components/linkedin/LinkedInStatsCards'
import type { LinkedInCampaign, LinkedInStats } from '../../services/linkedinService'

export default function LinkedInDashboard({
  stats,
  campaigns,
  onRefresh,
  onOpenCampaign,
  onRetry,
  onCancel,
  onSchedule,
  onEditCampaign,
  onRunNow,
  onExport,
  onDelete,
}: {
  stats: LinkedInStats | null
  campaigns: LinkedInCampaign[]
  onRefresh: () => void
  onOpenCampaign: (id: string) => void
  onRetry: (id: string) => void
  onCancel: (id: string) => void
  onSchedule: (campaign: LinkedInCampaign) => void
  onEditCampaign: (campaign: LinkedInCampaign) => void
  onRunNow: (campaign: LinkedInCampaign) => void
  onExport: (id: string) => void
  onDelete: (campaign: LinkedInCampaign) => void
}) {
  return <>
    <LinkedInStatsCards stats={stats} />
    <section className="panel">
      <div className="panelHead">
        <div><h2>Recent LinkedIn campaigns</h2><p>Click a campaign to open it. Shared with every user. Comments written by the target profiles on other people’s posts.</p></div>
        <button className="fancyBtn export" onClick={onRefresh}><RefreshCw size={15} /> Refresh</button>
      </div>
      <LinkedInCampaignTable
        campaigns={campaigns.slice(0, 10)}
        onOpenCampaign={onOpenCampaign}
        onRetry={onRetry}
        onCancel={onCancel}
        onSchedule={onSchedule}
        onEditCampaign={onEditCampaign}
        onRunNow={onRunNow}
        onExport={onExport}
        onDelete={onDelete}
      />
    </section>
  </>
}
