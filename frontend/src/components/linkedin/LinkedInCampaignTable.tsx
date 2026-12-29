import { Download, Pause, Play, RefreshCw, UserPlus, Users, XCircle } from 'lucide-react'
import { campaignProfileLabel, campaignStatus, isDaily, scheduleLabel, type LinkedInCampaign } from '../../services/linkedinService'

function formatDate(value?: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}

function enrichmentLabel(campaign: LinkedInCampaign) {
  if (!campaign.enrich_contacts) return 'Off'
  if (campaign.status === 'enriching') return 'Enriching'
  if (campaign.enriched_count) return `${campaign.enriched_count} enriched`
  if (campaign.status === 'completed') return campaign.total_comments ? 'None found' : '—'
  return 'Pending'
}

export default function LinkedInCampaignTable({
  campaigns,
  onViewLeads,
  onRetry,
  onCancel,
  onSchedule,
  onAddProfiles,
  onExport,
}: {
  campaigns: LinkedInCampaign[]
  onViewLeads: (id: string) => void
  onRetry: (id: string) => void
  onCancel: (id: string) => void
  onSchedule: (campaign: LinkedInCampaign) => void
  onAddProfiles: (campaign: LinkedInCampaign) => void
  onExport: (id: string) => void
}) {
  if (!campaigns.length) {
    return <div className="empty compact"><Users size={24} /><h3>No LinkedIn campaigns yet</h3><p>Create a campaign with LinkedIn profile URLs to collect their comments every day.</p></div>
  }
  return <div className="tableWrap">
    <table className="campaignTable">
      <thead>
        <tr>
          <th>CAMPAIGN</th>
          <th>PROFILES</th>
          <th className="numCell">LEADS</th>
          <th className="numCell">AUTHORS</th>
          <th>ENRICHMENT</th>
          <th>STATUS</th>
          <th>CREATED</th>
          <th>ACTIONS</th>
        </tr>
      </thead>
      <tbody>
        {campaigns.map(campaign => {
          const profile = campaignProfileLabel(campaign)
          const status = campaignStatus(campaign)
          const daily = isDaily(campaign)
          const multiple = (campaign.target_profile_urls?.length || 0) > 1
          return <tr key={campaign.id}>
            <td>
              <b className="truncate" title={campaign.name}>{campaign.name}</b>
              {daily && <small className="scheduleMeta">{scheduleLabel(campaign)}</small>}
              {campaign.error && <small className="errorText truncate" title={campaign.error}>{campaign.error}</small>}
            </td>
            <td>{multiple
              ? <span title={campaign.target_profile_urls!.join('\n')}>{profile}</span>
              : <a className="truncate" href={campaign.target_profile_url} target="_blank" rel="noreferrer" title={profile}>{profile}</a>}</td>
            <td className="numCell">{campaign.total_comments || 0}</td>
            <td className="numCell">{campaign.total_unique_authors || 0}</td>
            <td>{enrichmentLabel(campaign)}</td>
            <td><span className={`pill ${status}`}>{status}</span></td>
            <td>{formatDate(campaign.created_at)}</td>
            <td>
              <div className="rowActions">
                <button type="button" className="secondary" title="View leads" onClick={() => onViewLeads(campaign.id)}><Users size={13} /> Leads</button>
                {campaign.status === 'failed' && <button type="button" className="secondary" title="Retry campaign" onClick={() => onRetry(campaign.id)}><RefreshCw size={13} /> Retry</button>}
                {['pending', 'queued', 'running', 'enriching'].includes(campaign.status) && <button type="button" className="secondary" title={daily ? 'Cancel this run' : 'Cancel campaign'} onClick={() => onCancel(campaign.id)}><XCircle size={13} /> Cancel</button>}
                {daily && <button type="button" className="secondary" title={campaign.schedule_enabled ? 'Pause daily runs' : 'Resume daily runs'} onClick={() => onSchedule(campaign)}>
                  {campaign.schedule_enabled ? <><Pause size={13} /> Pause</> : <><Play size={13} /> Resume</>}
                </button>}
                {daily && <button type="button" className="secondary" title="Add more profiles" onClick={() => onAddProfiles(campaign)}><UserPlus size={13} /> Add profiles</button>}
                <button type="button" className="secondary" title="Export Excel" onClick={() => onExport(campaign.id)}><Download size={13} /> Export</button>
              </div>
            </td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}
