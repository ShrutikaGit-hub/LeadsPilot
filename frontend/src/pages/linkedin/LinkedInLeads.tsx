import { Download, Search } from 'lucide-react'
import LinkedInLeadsTable from '../../components/linkedin/LinkedInLeadsTable'
import ProfileFilter from '../../components/linkedin/ProfileFilter'
import { INDUSTRY_CATEGORIES, type LeadRelevance, type LinkedInCampaign, type LinkedInLead, type LinkedInProfileOption } from '../../services/linkedinService'

export default function LinkedInLeads({
  campaigns,
  leads,
  total,
  page,
  pageSize,
  search,
  campaignId,
  formStatus,
  relevance,
  industry,
  profileOptions,
  profiles,
  onProfiles,
  fromDate,
  toDate,
  onSearch,
  onCampaignId,
  onFormStatus,
  onRelevance,
  onIndustry,
  onMarkLead,
  onFromDate,
  onToDate,
  onPage,
  onExport,
}: {
  campaigns: LinkedInCampaign[]
  leads: LinkedInLead[]
  total: number
  page: number
  pageSize: number
  search: string
  campaignId: string
  formStatus: string
  relevance: string
  industry: string
  profileOptions: LinkedInProfileOption[]
  profiles: string[]
  onProfiles: (values: string[]) => void
  fromDate: string
  toDate: string
  onSearch: (value: string) => void
  onCampaignId: (value: string) => void
  onFormStatus: (value: string) => void
  onRelevance: (value: string) => void
  onIndustry: (value: string) => void
  onMarkLead: (lead: LinkedInLead, relevance: LeadRelevance) => void
  onFromDate: (value: string) => void
  onToDate: (value: string) => void
  onPage: (value: number) => void
  onExport: () => void
}) {
  const filtersActive = Boolean(search || campaignId || profiles.length || formStatus || relevance || industry || fromDate || toDate)
  const pages = Math.max(1, Math.ceil(total / pageSize))
  return <section className="panel campaignLeadsPanel">
    <div className="panelHead">
      <div><h2>All leads</h2><p>{total} lead{total === 1 ? '' : 's'} across all campaigns</p></div>
      <div className="filterBar">
        <label className="inlineField">From<input type="date" value={fromDate} onChange={e => onFromDate(e.target.value)} /></label>
        <label className="inlineField">To<input type="date" value={toDate} onChange={e => onToDate(e.target.value)} /></label>
        <label className="inlineField">Campaign
          <select value={campaignId} onChange={e => onCampaignId(e.target.value)}>
            <option value="">All campaigns</option>
            {campaigns.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        <ProfileFilter options={profileOptions} selected={profiles} onChange={onProfiles} />
        <label className="inlineField">Form fill
          <select value={formStatus} onChange={e => onFormStatus(e.target.value)}>
            <option value="">All</option>
            <option value="submitted">Submitted</option>
            <option value="queued">Queued</option>
            <option value="failed">Failed</option>
            <option value="skipped">Skipped</option>
            <option value="needs_review">Needs review</option>
            <option value="no_form">No form</option>
            <option value="no_website">No website</option>
            <option value="not_requested">Not requested</option>
          </select>
        </label>
        <label className="inlineField">Relevance
          <select value={relevance} onChange={e => onRelevance(e.target.value)}>
            <option value="">All</option>
            <option value="relevant">Relevant</option>
            <option value="not_relevant">Not relevant</option>
            <option value="unmarked">Not marked</option>
          </select>
        </label>
        <label className="inlineField">Category
          <select className="categorySelect" value={industry} onChange={e => onIndustry(e.target.value)}>
            <option value="">All</option>
            {INDUSTRY_CATEGORIES.map(option => <option key={option.id} value={String(option.id)}>{option.label}</option>)}
            <option value="uncategorized">Uncategorized</option>
          </select>
        </label>
        <label className="inlineField searchField">
          <input type="search" value={search} onChange={e => onSearch(e.target.value)} placeholder="Search name or post content" />
        </label>
        <button type="button" className="secondary clearBtn" disabled={!filtersActive} onClick={() => { onSearch(''); onCampaignId(''); onProfiles([]); onFormStatus(''); onRelevance(''); onIndustry(''); onFromDate(''); onToDate('') }}>Clear</button>
        <button type="button" className="secondary" onClick={onExport}><Download size={14} /> Export</button>
      </div>
    </div>
    {leads.length === 0 && filtersActive
      ? <div className="empty compact"><Search size={24} /><h3>No matching leads</h3><p>No leads match the selected filters.</p></div>
      : <LinkedInLeadsTable leads={leads} showCampaignMeta onMark={onMarkLead} />}
    {pages > 1 && <div className="paginationBar">
      <button type="button" className="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <small>Page {page} of {pages}</small>
      <button type="button" className="secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </div>}
  </section>
}
