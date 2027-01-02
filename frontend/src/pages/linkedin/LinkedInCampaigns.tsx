import { useState } from 'react'
import NoiseLeads from '../../components/linkedin/NoiseLeads'
import { Activity, Download, FilterX, Pause, Pencil, Play, RefreshCw, Search, Trash2, Users } from 'lucide-react'
import EmailTracking from '../../components/linkedin/EmailTracking'
import LinkedInLeadsTable from '../../components/linkedin/LinkedInLeadsTable'
import ProfileFilter from '../../components/linkedin/ProfileFilter'
import { INDUSTRY_CATEGORIES, brandLabel, campaignBrand, campaignProfileLabel as profileLabel, campaignStatus, isDaily, profileSlug, scheduleLabel, type LeadRelevance, type LinkedInCampaign, type LinkedInLead, type LinkedInProfileOption } from '../../services/linkedinService'

const ACTIVE = ['pending', 'queued', 'running', 'enriching', 'processing_submissions']
const FORM_STATUS_OPTIONS = [
  { value: 'submitted', label: 'Submitted' },
  { value: 'queued', label: 'Queued' },
  { value: 'failed', label: 'Failed' },
  { value: 'skipped', label: 'Skipped' },
  { value: 'needs_review', label: 'Needs review' },
  { value: 'no_form', label: 'No form' },
  { value: 'no_website', label: 'No website' },
  { value: 'not_requested', label: 'Not requested' },
]
const EMAIL_STATUS_OPTIONS = [
  { value: 'sent', label: 'Sent' },
  { value: 'opened', label: 'Opened' },
  { value: 'not_opened', label: 'Not opened' },
  { value: 'profile_clicked', label: 'Profile clicked' },
  { value: 'queued', label: 'Queued' },
  { value: 'failed', label: 'Failed' },
  { value: 'no_email', label: 'No email' },
  { value: 'skipped', label: 'Skipped' },
  { value: 'stopped', label: 'Stopped' },
  { value: 'bounced', label: 'Bounced' },
  { value: 'not_requested', label: 'Not requested' },
]

export default function LinkedInCampaigns({
  token,
  campaigns,
  selectedId,
  selectedCampaign,
  leads,
  total,
  page,
  pageSize,
  onPage,
  search,
  formStatus,
  emailStatus,
  relevance,
  industry,
  profileOptions,
  profiles,
  onProfiles,
  onRefresh,
  onSelect,
  onSearch,
  onFormStatus,
  onEmailStatus,
  onRelevance,
  onIndustry,
  onMarkLead,
  onRetry,
  onCancel,
  onSchedule,
  onRunNow,
  onExport,
  onEditCampaign,
  onDelete,
}: {
  token: string
  campaigns: LinkedInCampaign[]
  selectedId: string
  selectedCampaign: LinkedInCampaign | null
  leads: LinkedInLead[]
  total: number
  page: number
  pageSize: number
  onPage: (value: number) => void
  search: string
  formStatus: string
  emailStatus: string
  relevance: string
  industry: string
  profileOptions: LinkedInProfileOption[]
  profiles: string[]
  onProfiles: (values: string[]) => void
  onRefresh: () => void
  onSelect: (id: string) => void
  onSearch: (value: string) => void
  onFormStatus: (value: string) => void
  onEmailStatus: (value: string) => void
  onRelevance: (value: string) => void
  onIndustry: (value: string) => void
  onMarkLead: (lead: LinkedInLead, relevance: LeadRelevance) => void
  onRetry: (id: string) => void
  onCancel: (id: string) => void
  onSchedule: (campaign: LinkedInCampaign) => void
  onRunNow: (campaign: LinkedInCampaign) => void
  onExport: (id: string) => void
  onEditCampaign: (campaign: LinkedInCampaign) => void
  onDelete: (campaign: LinkedInCampaign) => void
}) {
  const [view, setView] = useState<'leads' | 'tracking' | 'noise'>('leads')
  const filtersActive = Boolean(search || formStatus || emailStatus || relevance || industry || profiles.length)
  const pages = Math.max(1, Math.ceil(total / pageSize))
  return <div className="campaignWorkspace linkedinCampaignWorkspace">
    <section className="panel campaignListPanel">
      <div className="panelHead"><div><h2>All campaigns</h2><p>Select a campaign to open it.</p></div><button className="fancyBtn export" onClick={onRefresh}><RefreshCw size={15} /> Refresh</button></div>
      {campaigns.length === 0 ? <div className="empty"><h3>No campaigns yet</h3><p>Create a LinkedIn campaign first.</p></div> : <div className="campaignItems">{campaigns.map(campaign => (
        <button type="button" key={campaign.id} onClick={() => onSelect(campaign.id)} className={`campaignItem ${selectedId === campaign.id ? 'selected' : ''}`}>
          <span className="campaignItemTop"><b>{campaign.name}</b><span className={`pill ${campaignStatus(campaign)}`}>{campaignStatus(campaign)}</span></span>
          <small className="brandTag">{brandLabel(campaignBrand(campaign))}</small>
          <small>{profileLabel(campaign)}</small>
          {isDaily(campaign) && <small>{scheduleLabel(campaign)}</small>}
          <span className="campaignItemBottom"><span>{campaign.total_comments || 0} leads</span><span>Open campaign →</span></span>
          {campaign.error && <small className="errorText">{campaign.error}</small>}
        </button>
      ))}</div>}
    </section>
    <section className="panel campaignLeadsPanel linkedinLeadsPanel">
      <div className="panelHead">
        <div>
          <h2>{selectedCampaign ? `${selectedCampaign.name} · Leads` : 'Campaign leads'}</h2>
          <p>{selectedCampaign ? `${brandLabel(campaignBrand(selectedCampaign))} · ${profileLabel(selectedCampaign)} · ${total} leads` : 'Choose a campaign from the left to view its leads.'}</p>
        </div>
        {selectedCampaign && <div className="campaignActions">
          {selectedCampaign.status === 'failed' && <button className="fancyBtn retry" onClick={() => onRetry(selectedCampaign.id)}>Retry</button>}
          {ACTIVE.includes(selectedCampaign.status) && <button className="fancyBtn cancel" onClick={() => onCancel(selectedCampaign.id)}>Cancel</button>}
          {isDaily(selectedCampaign) && !ACTIVE.includes(selectedCampaign.status) && selectedCampaign.status !== 'failed' &&
            <button className="fancyBtn run" onClick={() => onRunNow(selectedCampaign)}><Play size={15} /> Run now</button>}
          {isDaily(selectedCampaign) && <button className="fancyBtn pause" onClick={() => onSchedule(selectedCampaign)}>
            {selectedCampaign.schedule_enabled ? <><Pause size={15} /> Pause</> : <><Play size={15} /> Resume</>}
          </button>}
          {isDaily(selectedCampaign) && <button className="fancyBtn edit" onClick={() => onEditCampaign(selectedCampaign)}><Pencil size={15} /> Edit campaign</button>}
          <button className="fancyBtn export" onClick={() => onExport(selectedCampaign.id)}><Download size={15} /> Export Excel</button>
          <button className="fancyBtn delete" onClick={() => onDelete(selectedCampaign)}><Trash2 size={15} /> Delete</button>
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
      {selectedCampaign && <div className="adminTabs campaignViewTabs">
        <button type="button" className={`secondary ${view === 'leads' ? 'activeTab' : ''}`} aria-pressed={view === 'leads'} onClick={() => setView('leads')}><Users size={15} /> Leads</button>
        <button type="button" className={`secondary ${view === 'tracking' ? 'activeTab' : ''}`} aria-pressed={view === 'tracking'} onClick={() => setView('tracking')}><Activity size={15} /> Tracking</button>
        <button type="button" className={`secondary ${view === 'noise' ? 'activeTab' : ''}`} aria-pressed={view === 'noise'} onClick={() => setView('noise')}><FilterX size={15} /> Noise</button>
      </div>}
      {selectedCampaign && view === 'noise' ? <NoiseLeads key={selectedCampaign.id} token={token} campaignId={selectedCampaign.id} onReleased={onRefresh} />
        : selectedCampaign && view === 'tracking' ? <EmailTracking key={selectedCampaign.id} token={token} campaignId={selectedCampaign.id} /> : <>
      {selectedCampaign && <div className="filterRow linkedinFilterRow">
        <label className="inlineField searchField"><Search size={14} />
          <input type="search" value={search} onChange={e => onSearch(e.target.value)} placeholder="Search name or post content" aria-label="Lead search" />
        </label>
        <ProfileFilter key={selectedCampaign.id} options={profileOptions} selected={profiles} onChange={onProfiles} />
        <label className="inlineField">
          <select aria-label="Form fill" value={formStatus} onChange={e => onFormStatus(e.target.value)}>
            <option value="">Form fill</option>
            {FORM_STATUS_OPTIONS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </label>
        <label className="inlineField">
          <select aria-label="Email sending" value={emailStatus} onChange={e => onEmailStatus(e.target.value)}>
            <option value="">Email</option>
            {EMAIL_STATUS_OPTIONS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </label>
        <label className="inlineField">
          <select aria-label="Relevance" value={relevance} onChange={e => onRelevance(e.target.value)}>
            <option value="">Relevance</option>
            <option value="relevant">Relevant</option>
            <option value="not_relevant">Not relevant</option>
            <option value="unmarked">Not marked</option>
          </select>
        </label>
        <label className="inlineField">
          <select className="categorySelect" aria-label="Category" value={industry} onChange={e => onIndustry(e.target.value)}>
            <option value="">Category</option>
            {INDUSTRY_CATEGORIES.map(option => <option key={option.id} value={String(option.id)}>{option.label}</option>)}
            <option value="uncategorized">Uncategorized</option>
          </select>
        </label>
        <button type="button" className="secondary clearBtn" disabled={!filtersActive} onClick={() => { onSearch(''); onFormStatus(''); onEmailStatus(''); onRelevance(''); onIndustry(''); onProfiles([]) }}>Clear</button>
        <small className="filterCount">{leads.length} of {total}</small>
      </div>}
      {selectedCampaign
        ? (leads.length === 0 && !filtersActive && selectedCampaign.status === 'scheduled'
          ? <div className="empty compact"><h3>Waiting for the first run</h3><p>{selectedCampaign.schedule_enabled ? `${scheduleLabel(selectedCampaign)}. Leads will appear here after that run.` : 'Resume the schedule or use Run now to collect leads.'}</p></div>
          : leads.length === 0 && filtersActive
          ? <div className="empty compact"><Search size={24} /><h3>No matching leads</h3><p>Try a different name, post content, profile, category, form-fill status, email status, or relevance.</p></div>
          : <LinkedInLeadsTable leads={leads} onMark={onMarkLead} />)
        : <div className="empty compact"><Users size={24} /><h3>No campaign selected</h3><p>Choose a campaign from the left.</p></div>}
      {selectedCampaign && pages > 1 && <div className="paginationBar">
        <button type="button" className="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <small>Page {page} of {pages}</small>
        <button type="button" className="secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>}
      </>}
    </section>
  </div>
}
