import { Activity, Building2, LayoutDashboard, MessageSquare, Users } from 'lucide-react'
import type { LinkedInStats } from '../../services/linkedinService'

export default function LinkedInStatsCards({ stats }: { stats: LinkedInStats | null }) {
  return <section className="stats five">
    <div className="stat"><span>Total LinkedIn Campaigns</span><strong>{stats?.total_campaigns ?? '—'}</strong><small><LayoutDashboard size={14} /> Shared campaigns</small></div>
    <div className="stat"><span>Total Comments Extracted</span><strong>{stats?.total_comments ?? '—'}</strong><small><MessageSquare size={14} /> Across campaigns</small></div>
    <div className="stat"><span>Total Unique Post Authors</span><strong>{stats?.total_unique_authors ?? '—'}</strong><small><Users size={14} /> Original post authors</small></div>
    <div className="stat"><span>Enriched Leads</span><strong>{stats?.enriched_leads ?? '—'}</strong><small><Building2 size={14} /> Public business details</small></div>
    <div className="stat"><span>Active Campaigns</span><strong>{stats?.active_campaigns ?? '—'}</strong><small><Activity size={14} /> Processing now</small></div>
  </section>
}
