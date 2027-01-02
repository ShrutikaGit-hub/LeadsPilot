import { Download, Pause, Pencil, Play, RefreshCw, Trash2, Users, XCircle } from 'lucide-react'
import { brandLabel, campaignBrand, campaignProfileLabel, campaignStatus, isDaily, scheduleLabel, type LinkedInCampaign } from '../../services/linkedinService'

function formatDate(value?: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}

export default function LinkedInCampaignTable({
  campaigns,
  onOpenCampaign,
  onRetry,
  onCancel,
  onSchedule,
  onEditCampaign,
  onRunNow,
  onExport,
  onDelete,
}: {
  campaigns: LinkedInCampaign[]
  onOpenCampaign: (id: string) => void
  onRetry: (id: string) => void
  onCancel: (id: string) => void
  onSchedule: (campaign: LinkedInCampaign) => void
  onEditCampaign: (campaign: LinkedInCampaign) => void
  onRunNow: (campaign: LinkedInCampaign) => void
  onExport: (id: string) => void
  onDelete: (campaign: LinkedInCampaign) => void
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
          return <tr key={campaign.id} className="campaignOpenRow" onClick={() => onOpenCampaign(campaign.id)}>
            <td>
              <button type="button" className="campaignNameBtn" title={`Open ${campaign.name}`} onClick={e => { e.stopPropagation(); onOpenCampaign(campaign.id) }}>
                <b className="truncate">{campaign.name}</b>
              </button>
              <small className="brandTag">{brandLabel(campaignBrand(campaign))}</small>
              {daily && <small className="scheduleMeta">{scheduleLabel(campaign)}</small>}
              {campaign.error && <small className="errorText truncate" title={campaign.error}>{campaign.error}</small>}
            </td>
            <td onClick={e => e.stopPropagation()}>{multiple
              ? <span title={campaign.target_profile_urls!.join('\n')}>{profile}</span>
              : <a className="truncate" href={campaign.target_profile_url} target="_blank" rel="noreferrer" title={profile}>{profile}</a>}</td>
            <td className="numCell">{campaign.total_comments || 0}</td>
            <td className="numCell">{campaign.total_unique_authors || 0}</td>
            <td><span className={`pill ${status}`}>{status}</span></td>
            <td>{formatDate(campaign.created_at)}</td>
            <td onClick={e => e.stopPropagation()}>
              <div className="rowActions">
                {campaign.status === 'failed' && <button type="button" className="fancyBtn retry" title="Retry campaign" onClick={() => onRetry(campaign.id)}><RefreshCw size={13} /> Retry</button>}
                {['pending', 'queued', 'running', 'enriching', 'processing_submissions'].includes(campaign.status) && <button type="button" className="fancyBtn cancel" title={daily ? 'Cancel this run' : 'Cancel campaign'} onClick={() => onCancel(campaign.id)}><XCircle size={13} /> Cancel</button>}
                {daily && <button type="button" className="fancyBtn pause" title={campaign.schedule_enabled ? 'Pause daily runs' : 'Resume daily runs'} onClick={() => onSchedule(campaign)}>
                  {campaign.schedule_enabled ? <><Pause size={13} /> Pause</> : <><Play size={13} /> Resume</>}
                </button>}
                {daily && <button type="button" className="fancyBtn edit" title="Edit campaign" onClick={() => onEditCampaign(campaign)}><Pencil size={13} /> Edit campaign</button>}
                {daily && !['pending', 'queued', 'running', 'enriching', 'processing_submissions'].includes(campaign.status) && campaign.status !== 'failed' &&
                  <button type="button" className="fancyBtn run" title="Run this campaign now" onClick={() => onRunNow(campaign)}><Play size={13} /> Run now</button>}
                <button type="button" className="fancyBtn export" title="Export Excel" onClick={() => onExport(campaign.id)}><Download size={13} /> Export</button>
                <button type="button" className="fancyBtn delete" title="Delete campaign" onClick={() => onDelete(campaign)}><Trash2 size={13} /> Delete</button>
              </div>
            </td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}
