import { Download, Pause, Play, RefreshCw, Search, UserPlus, Users } from 'lucide-react'
import LinkedInLeadsTable from '../../components/linkedin/LinkedInLeadsTable'
import ProfileFilter from '../../components/linkedin/ProfileFilter'
import { campaignProfileLabel as profileLabel, campaignStatus, isDaily, profileSlug, scheduleLabel, type LinkedInCampaign, type LinkedInLead, type LinkedInProfileOption } from '../../services/linkedinService'

const ACTIVE = ['pending', 'queued', 'running', 'enriching']

export default function LinkedInCampaigns({
  campaigns,
  selectedId,
  selectedCampaign,
  leads,
  total,
  page,
  pageSize,
  onPage,
  search,
  enrichmentStatus,
  profileOptions,
  profiles,
  onProfiles,
  onAddProfiles,
  onRefresh,
  onSelect,
  onSearch,
  onEnrichmentStatus,
  onRetry,
  onCancel,
  onSchedule,
  onRunNow,
  onExport,
}: {
  campaigns: LinkedInCampaign[]
  selectedId: string
  selectedCampaign: LinkedInCampaign | null
  leads: LinkedInLead[]
  total: number
  page: number
  pageSize: number
  onPage: (value: number) => void
  search: string
  enrichmentStatus: string
  profileOptions: LinkedInProfileOption[]
  profiles: string[]
  onProfiles: (values: string[]) => void
  onAddProfiles: (campaign: LinkedInCampaign) => void
  onRefresh: () => void
  onSelect: (id: string) => void
  onSearch: (value: string) => void
  onEnrichmentStatus: (value: string) => void
  onRetry: (id: string) => void
  onCancel: (id: string) => void
  onSchedule: (campaign: LinkedInCampaign) => void
  onRunNow: (campaign: LinkedInCampaign) => void
  onExport: (id: string) => void
}) {
  const filtersActive = Boolean(search || enrichmentStatus || profiles.length)
  const pages = Math.max(1, Math.ceil(total / pageSize))
  return <div className="campaignWorkspace">
    <section className="panel campaignListPanel">
      <div className="panelHead"><div><h2>All campaigns</h2><p>Select a campaign to view its leads.</p></div><button className="secondary" onClick={onRefresh}><RefreshCw size={15} /> Refresh</button></div>
      {campaigns.length === 0 ? <div className="empty"><h3>No campaigns yet</h3><p>Create a LinkedIn campaign first.</p></div> : <div className="campaignItems">{campaigns.map(campaign => (
        <button type="button" key={campaign.id} onClick={() => onSelect(campaign.id)} className={`campaignItem ${selectedId === campaign.id ? 'selected' : ''}`}>
          <span className="campaignItemTop"><b>{campaign.name}</b><span className={`pill ${campaignStatus(campaign)}`}>{campaignStatus(campaign)}</span></span>
          <small>{profileLabel(campaign)}</small>
          {isDaily(campaign) && <small>{scheduleLabel(campaign)}</small>}
          <span className="campaignItemBottom"><span>{campaign.total_comments || 0} leads</span><span>View leads →</span></span>
          {campaign.error && <small className="errorText">{campaign.error}</small>}
        </button>
      ))}</div>}
    </section>
    <section className="panel campaignLeadsPanel">
      <div className="panelHead">
        <div>
          <h2>{selectedCampaign ? `${selectedCampaign.name} · Leads` : 'Campaign leads'}</h2>
          <p>{selectedCampaign ? `${profileLabel(selectedCampaign)} · ${total} leads` : 'Choose a campaign from the left to view its leads.'}</p>
        </div>
        {selectedCampaign && <div className="campaignActions linkedinActions">
          {isDaily(selectedCampaign) && <button type="button" className="secondary" onClick={() => onAddProfiles(selectedCampaign)}><UserPlus size={15} /> Add profiles</button>}
          {selectedCampaign.status === 'failed' && <button className="secondary" onClick={() => onRetry(selectedCampaign.id)}>Retry</button>}
          {ACTIVE.includes(selectedCampaign.status) && <button className="secondary" onClick={() => onCancel(selectedCampaign.id)}>Cancel</button>}
          {isDaily(selectedCampaign) && !ACTIVE.includes(selectedCampaign.status) && selectedCampaign.status !== 'failed' &&
            <button className="secondary" onClick={() => onRunNow(selectedCampaign)}><Play size={15} /> Run now</button>}
          {isDaily(selectedCampaign) && <button className="secondary" onClick={() => onSchedule(selectedCampaign)}>
            {selectedCampaign.schedule_enabled ? <><Pause size={15} /> Pause</> : <><Play size={15} /> Resume</>}
          </button>}
          <button className="secondary" onClick={() => onExport(selectedCampaign.id)}><Download size={15} /> Export Excel</button>
        </div>}
      </div>
      {selectedCampaign && isDaily(selectedCampaign) && <details className="campaignProfiles" key={selectedCampaign.id}>
        <summary>
          {scheduleLabel(selectedCampaign)}
          {selectedCampaign.last_run_at && ` · Last run ${new Date(selectedCampaign.last_run_at).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}`}
          {selectedCampaign.status === 'completed' && ` (${selectedCampaign.last_run_added || 0} new)`}
          {' · View profiles'}
        </summary>
        <div className="campaignProfileList">
          {(selectedCampaign.target_profile_urls || []).map(url => <a key={url} href={url} target="_blank" rel="noreferrer" title={url}>{profileOptions.find(o => o.value === profileSlug(url).toLowerCase())?.label || profileSlug(url)}</a>)}
        </div>
      </details>}
      {selectedCampaign && <div className="filterRow">
        <label className="inlineField searchField"><Search size={14} />
          <input type="search" value={search} onChange={e => onSearch(e.target.value)} placeholder="Search name or post content" aria-label="Lead search" />
        </label>
        <ProfileFilter key={selectedCampaign.id} options={profileOptions} selected={profiles} onChange={onProfiles} />
        <label className="inlineField">Enrichment
          <select value={enrichmentStatus} onChange={e => onEnrichmentStatus(e.target.value)}>
            <option value="">All</option>
            <option value="enriched">Enriched</option>
            <option value="not_found">Not found</option>
            <option value="pending">Pending</option>
            <option value="skipped">Skipped</option>
          </select>
        </label>
        <button type="button" className="secondary clearBtn" disabled={!filtersActive} onClick={() => { onSearch(''); onEnrichmentStatus(''); onProfiles([]) }}>Clear</button>
        <small className="filterCount">{leads.length} of {total}</small>
      </div>}
      {selectedCampaign
        ? (leads.length === 0 && !filtersActive && selectedCampaign.status === 'scheduled'
          ? <div className="empty compact"><h3>Waiting for the first run</h3><p>{selectedCampaign.schedule_enabled ? `${scheduleLabel(selectedCampaign)}. Leads will appear here after that run.` : 'Resume the schedule or use Run now to collect leads.'}</p></div>
          : leads.length === 0 && filtersActive
          ? <div className="empty compact"><Search size={24} /><h3>No matching leads</h3><p>Try a different name, post content, profile, or enrichment status.</p></div>
          : <LinkedInLeadsTable leads={leads} />)
        : <div className="empty compact"><Users size={24} /><h3>No campaign selected</h3><p>Choose a campaign from the left.</p></div>}
      {selectedCampaign && pages > 1 && <div className="paginationBar">
        <button type="button" className="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <small>Page {page} of {pages}</small>
        <button type="button" className="secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>}
    </section>
  </div>
}
