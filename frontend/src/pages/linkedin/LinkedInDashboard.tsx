import { RefreshCw } from 'lucide-react'
import LinkedInCampaignTable from '../../components/linkedin/LinkedInCampaignTable'
import LinkedInStatsCards from '../../components/linkedin/LinkedInStatsCards'
import type { LinkedInCampaign, LinkedInStats } from '../../services/linkedinService'

export default function LinkedInDashboard({
  stats,
  campaigns,
  onRefresh,
  onViewLeads,
  onRetry,
  onCancel,
  onSchedule,
  onAddProfiles,
  onExport,
}: {
  stats: LinkedInStats | null
  campaigns: LinkedInCampaign[]
  onRefresh: () => void
  onViewLeads: (id: string) => void
  onRetry: (id: string) => void
  onCancel: (id: string) => void
  onSchedule: (campaign: LinkedInCampaign) => void
  onAddProfiles: (campaign: LinkedInCampaign) => void
  onExport: (id: string) => void
}) {
  return <>
    <LinkedInStatsCards stats={stats} />
    <section className="panel">
      <div className="panelHead">
        <div><h2>Recent LinkedIn campaigns</h2><p>Shared with every user. Comments written by the target profiles on other people’s posts.</p></div>
        <button className="secondary" onClick={onRefresh}><RefreshCw size={15} /> Refresh</button>
      </div>
      <LinkedInCampaignTable
        campaigns={campaigns.slice(0, 10)}
        onViewLeads={onViewLeads}
        onRetry={onRetry}
        onCancel={onCancel}
        onSchedule={onSchedule}
        onAddProfiles={onAddProfiles}
        onExport={onExport}
      />
    </section>
  </>
}
