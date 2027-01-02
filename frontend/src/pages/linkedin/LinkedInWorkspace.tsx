import { useEffect, useRef, useState } from 'react'
import EditCampaignForm from '../../components/linkedin/EditCampaignForm'
import LinkedInCampaignForm from '../../components/linkedin/LinkedInCampaignForm'
import ResumeCampaignForm from '../../components/linkedin/ResumeCampaignForm'
import { brandConfig, brandLabel, campaignBrand, type BrandOption, type CampaignBrand, formatHour, isDaily, linkedinService, type LeadRelevance, type LinkedInCampaign, type LinkedInCampaignEditPayload, type LinkedInCampaignPayload, type LinkedInConfig, type LinkedInLead, type LinkedInOutreachPayload, type LinkedInProfileOption, type LinkedInStats } from '../../services/linkedinService'
import LinkedInCampaigns from './LinkedInCampaigns'
import LinkedInDashboard from './LinkedInDashboard'
import LinkedInLeads from './LinkedInLeads'
import LinkedInReportPage from './LinkedInReport'

export type LinkedInTab = 'linkedin-dashboard' | 'linkedin-campaigns' | 'linkedin-leads' | 'linkedin-campaign' | 'linkedin-report'

const ACTIVE = ['pending', 'queued', 'running', 'enriching', 'processing_submissions']

export default function LinkedInWorkspace({
  token,
  tab,
  brand,
  brands,
  onBrandAdded,
  showForm,
  onShowForm,
  onTab,
  onError,
}: {
  token: string
  tab: LinkedInTab
  brand: CampaignBrand
  brands: BrandOption[]
  onBrandAdded: (brand: BrandOption) => void
  showForm: boolean
  onShowForm: (value: boolean) => void
  onTab: (tab: LinkedInTab, campaignId?: string) => void
  onError: (message: string) => void
}) {
  const [config, setConfig] = useState<LinkedInConfig | null>(null)
  const [stats, setStats] = useState<LinkedInStats | null>(null)
  const [campaigns, setCampaigns] = useState<LinkedInCampaign[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [campaignLeads, setCampaignLeads] = useState<LinkedInLead[]>([])
  const [campaignTotal, setCampaignTotal] = useState(0)
  const [campaignPage, setCampaignPage] = useState(1)
  const [campaignSearch, setCampaignSearch] = useState('')
  const [campaignFormStatus, setCampaignFormStatus] = useState('')
  const [campaignEmailStatus, setCampaignEmailStatus] = useState('')
  const [campaignRelevance, setCampaignRelevance] = useState('')
  const [campaignIndustry, setCampaignIndustry] = useState('')
  const [campaignProfiles, setCampaignProfiles] = useState<string[]>([])
  const [allProfiles, setAllProfiles] = useState<string[]>([])
  const [profileOptions, setProfileOptions] = useState<LinkedInProfileOption[]>([])
  const [editingCampaignId, setEditingCampaignId] = useState('')
  const [resumingCampaignId, setResumingCampaignId] = useState('')
  const [allLeads, setAllLeads] = useState<LinkedInLead[]>([])
  const [allTotal, setAllTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [campaignFilter, setCampaignFilter] = useState('')
  const [formStatus, setFormStatus] = useState('')
  const [emailStatus, setEmailStatus] = useState('')
  const [relevance, setRelevance] = useState('')
  const [industry, setIndustry] = useState('')
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const [creating, setCreating] = useState(false)
  const [formError, setFormError] = useState('')
  const [notice, setNotice] = useState('')
  const pageSize = 200
  const campaignsTab = tab === 'linkedin-campaigns' || tab === 'linkedin-campaign'
  const brandCampaigns = campaigns.filter(c => campaignBrand(c) === brand)
  const [shownBrand, setShownBrand] = useState(brand)
  const latestBrand = useRef(brand)
  latestBrand.current = brand

  // Reset before rendering so one brand's leads and filters never show under the other.
  if (shownBrand !== brand) {
    setShownBrand(brand)
    setAllLeads([])
    setAllTotal(0)
    setPage(1)
    setSearch('')
    setCampaignFilter('')
    setAllProfiles([])
    setProfileOptions([])
    setFormStatus('')
    setEmailStatus('')
    setRelevance('')
    setIndustry('')
    setFromDate('')
    setToDate('')
  }

  async function loadOverview() {
    try {
      const [cfg, st, list] = await Promise.all([
        linkedinService.config(token),
        linkedinService.stats(token),
        linkedinService.campaigns(token),
      ])
      setConfig(cfg)
      setStats(st)
      setCampaigns(list)
      return list
    } catch (err: any) {
      onError(err.message || 'Could not load LinkedIn campaigns')
      return [] as LinkedInCampaign[]
    }
  }

  async function loadCampaignLeads(campaignId = selectedId) {
    if (!campaignId) {
      setCampaignLeads([])
      setCampaignTotal(0)
      return
    }
    const params = new URLSearchParams({
      page: String(campaignPage),
      page_size: String(pageSize),
      sort: 'created_at',
      order: 'desc',
    })
    if (campaignSearch.trim()) params.set('q', campaignSearch.trim())
    if (campaignFormStatus) params.set('form_submit_status', campaignFormStatus)
    if (campaignEmailStatus) params.set('email_status', campaignEmailStatus)
    if (campaignRelevance) params.set('relevance', campaignRelevance)
    if (campaignIndustry) params.set('industry', campaignIndustry)
    if (campaignProfiles.length) params.set('profiles', campaignProfiles.join(','))
    try {
      const data = await linkedinService.results(token, campaignId, params)
      setCampaignLeads(data.items)
      setCampaignTotal(data.total)
    } catch (err: any) {
      onError(err.message || 'Could not load LinkedIn campaign leads')
    }
  }

  async function loadAllLeads(nextPage = page) {
    const params = new URLSearchParams({
      page: String(nextPage),
      page_size: String(pageSize),
      sort: 'created_at',
      order: 'desc',
      brand,
    })
    if (search.trim()) params.set('q', search.trim())
    if (campaignFilter) params.set('campaign_id', campaignFilter)
    if (allProfiles.length) params.set('profiles', allProfiles.join(','))
    if (formStatus) params.set('form_submit_status', formStatus)
    if (emailStatus) params.set('email_status', emailStatus)
    if (relevance) params.set('relevance', relevance)
    if (industry) params.set('industry', industry)
    if (fromDate) params.set('from_date', fromDate)
    if (toDate) params.set('to_date', toDate)
    try {
      const data = await linkedinService.leads(token, params)
      if (latestBrand.current !== brand) return
      setAllLeads(data.items)
      setAllTotal(data.total)
    } catch (err: any) {
      if (latestBrand.current === brand) onError(err.message || 'Could not load LinkedIn leads')
    }
  }

  useEffect(() => { loadOverview() }, [token])

  useEffect(() => {
    if (!campaignsTab) return
    if (!selectedId && campaigns.length) {
      setSelectedId(campaigns[0].id)
      return
    }
    if (selectedId) loadCampaignLeads(selectedId)
  }, [campaignsTab, selectedId, campaigns, campaignPage, campaignSearch, campaignFormStatus, campaignEmailStatus, campaignRelevance, campaignIndustry, campaignProfiles])

  useEffect(() => {
    if (tab === 'linkedin-leads') loadAllLeads(page)
  }, [tab, brand, page, search, campaignFilter, allProfiles, formStatus, emailStatus, relevance, industry, fromDate, toDate])

  useEffect(() => { setProfileOptions([]) }, [campaignsTab, tab, brand, selectedId, campaignFilter])

  useEffect(() => {
    if (!campaignsTab && tab !== 'linkedin-leads') return
    if (campaignsTab && !selectedId) return
    let cancelled = false
    linkedinService.profiles(token, campaignsTab ? selectedId : campaignFilter, campaignsTab ? '' : brand)
      .then(items => { if (!cancelled) setProfileOptions(items) })
      .catch((err: any) => { if (!cancelled) onError(err.message || 'Could not load LinkedIn profiles') })
    return () => { cancelled = true }
  }, [token, tab, brand, campaignsTab, selectedId, campaignFilter, campaigns])

  useEffect(() => {
    const active = campaigns.some(c => ACTIVE.includes(c.status))
    const scheduled = campaigns.some(c => isDaily(c) && c.schedule_enabled)
    if (!active && !scheduled) return
    const timer = window.setInterval(() => {
      loadOverview()
      if (campaignsTab && selectedId) loadCampaignLeads(selectedId)
      if (tab === 'linkedin-leads') loadAllLeads(page)
    }, active ? 8000 : 60000)
    return () => window.clearInterval(timer)
  }, [campaigns, tab, brand, page, selectedId, campaignPage, campaignSearch, campaignFormStatus, campaignEmailStatus, campaignRelevance, campaignIndustry, campaignProfiles, search, campaignFilter, allProfiles, formStatus, emailStatus, relevance, industry, fromDate, toDate])

  function selectCampaign(id: string) {
    setSelectedId(id)
    setCampaignPage(1)
    setCampaignSearch('')
    setCampaignFormStatus('')
    setCampaignEmailStatus('')
    setCampaignRelevance('')
    setCampaignIndustry('')
    setCampaignProfiles([])
  }

  function viewCampaign(id: string) {
    selectCampaign(id)
    onTab('linkedin-campaigns', id)
  }

  async function createCampaign(payload: LinkedInCampaignPayload) {
    setCreating(true)
    setFormError('')
    try {
      const data = await linkedinService.createCampaign(token, payload)
      onShowForm(false)
      setNotice(`${brandLabel(payload.brand)} LinkedIn campaign created. It will run daily at ${formatHour(config?.daily_run_hour)}.`)
      await loadOverview()
      viewCampaign(data.id)
    } catch (err: any) {
      setFormError(err.message || 'Could not create LinkedIn campaign')
    } finally {
      setCreating(false)
    }
  }

  async function retry(id: string) {
    try {
      await linkedinService.startCampaign(token, id)
      setNotice('LinkedIn campaign queued again.')
      await loadOverview()
    } catch (err: any) {
      onError(err.message || 'Could not retry campaign')
    }
  }

  async function runNow(campaign: LinkedInCampaign) {
    const count = campaign.target_profile_urls?.length || 1
    if (!window.confirm(`Collect the last 24 hours of comments from ${count} profile${count === 1 ? '' : 's'} now? This uses Apify credits.`)) return
    try {
      await linkedinService.startCampaign(token, campaign.id)
      setNotice('LinkedIn campaign run queued.')
      await loadOverview()
    } catch (err: any) {
      onError(err.message || 'Could not start campaign')
    }
  }

  async function toggleSchedule(campaign: LinkedInCampaign) {
    if (!campaign.schedule_enabled) {
      setResumingCampaignId(campaign.id)
      return
    }
    try {
      const data = await linkedinService.setSchedule(token, campaign.id, false)
      setNotice(data.message)
      await loadOverview()
    } catch (err: any) {
      onError(err.message || 'Could not update the schedule')
    }
  }

  async function resumeCampaign(campaign: LinkedInCampaign, payload: LinkedInOutreachPayload) {
    const data = await linkedinService.setSchedule(token, campaign.id, true, payload)
    setNotice(data.message)
    await loadOverview()
  }

  async function editCampaign(id: string, payload: LinkedInCampaignEditPayload) {
    const data = await linkedinService.editCampaign(token, id, payload)
    setNotice(data.message)
    await loadOverview()
  }

  async function markLead(lead: LinkedInLead, value: LeadRelevance) {
    try {
      await linkedinService.setRelevance(token, lead.id, value)
      const apply = (items: LinkedInLead[]) => items.map(item => item.id === lead.id ? { ...item, relevance: value } : item)
      setCampaignLeads(apply)
      setAllLeads(apply)
      // With a relevance filter on, the lead may no longer belong in the list.
      if (campaignsTab && campaignRelevance) await loadCampaignLeads(selectedId)
      if (tab === 'linkedin-leads' && relevance) await loadAllLeads(page)
    } catch (err: any) {
      onError(err.message || 'Could not mark this lead')
    }
  }

  async function deleteCampaign(campaign: LinkedInCampaign) {
    if (!window.confirm(`Delete “${campaign.name}” and all of its leads? This cannot be undone.`)) return
    try {
      const data = await linkedinService.deleteCampaign(token, campaign.id)
      setNotice(data.message)
      if (selectedId === campaign.id) setSelectedId('')
      await loadOverview()
    } catch (err: any) {
      onError(err.message || 'Could not delete campaign')
    }
  }

  async function cancel(id: string) {
    try {
      await linkedinService.cancelCampaign(token, id)
      setNotice('LinkedIn campaign cancelled.')
      await loadOverview()
      if (campaignsTab && selectedId) loadCampaignLeads(selectedId)
    } catch (err: any) {
      onError(err.message || 'Could not cancel campaign')
    }
  }

  async function exportCampaign(id: string) {
    try {
      await linkedinService.exportCampaign(token, id, 'linkedin-campaign-leads.xlsx')
    } catch (err: any) {
      onError(err.message || 'Excel export failed')
    }
  }

  async function exportSelectedCampaign(id: string) {
    const params = new URLSearchParams({ campaign_id: id })
    if (campaignSearch.trim()) params.set('q', campaignSearch.trim())
    if (campaignFormStatus) params.set('form_submit_status', campaignFormStatus)
    if (campaignEmailStatus) params.set('email_status', campaignEmailStatus)
    if (campaignRelevance) params.set('relevance', campaignRelevance)
    if (campaignIndustry) params.set('industry', campaignIndustry)
    if (campaignProfiles.length) params.set('profiles', campaignProfiles.join(','))
    try {
      await linkedinService.exportLeads(token, params, 'linkedin-campaign-leads.xlsx')
    } catch (err: any) {
      onError(err.message || 'Excel export failed')
    }
  }

  async function exportLeads() {
    const params = new URLSearchParams({ brand })
    if (search.trim()) params.set('q', search.trim())
    if (campaignFilter) params.set('campaign_id', campaignFilter)
    if (allProfiles.length) params.set('profiles', allProfiles.join(','))
    if (formStatus) params.set('form_submit_status', formStatus)
    if (emailStatus) params.set('email_status', emailStatus)
    if (relevance) params.set('relevance', relevance)
    if (industry) params.set('industry', industry)
    if (fromDate) params.set('from_date', fromDate)
    if (toDate) params.set('to_date', toDate)
    try {
      await linkedinService.exportLeads(token, params, `leadpilot-${brand}-linkedin-leads.xlsx`)
    } catch (err: any) {
      onError(err.message || 'Excel export failed')
    }
  }

  const selectedCampaign = campaigns.find(c => c.id === selectedId) || null
  const editingCampaign = campaigns.find(c => c.id === editingCampaignId) || null
  const resumingCampaign = campaigns.find(c => c.id === resumingCampaignId) || null

  return <>
    {notice && <div className="success">{notice}</div>}
    {tab === 'linkedin-dashboard' && <LinkedInDashboard
      stats={stats}
      campaigns={campaigns}
      onRefresh={loadOverview}
      onOpenCampaign={viewCampaign}
      onRetry={retry}
      onCancel={cancel}
      onSchedule={toggleSchedule}
      onEditCampaign={campaign => setEditingCampaignId(campaign.id)}
      onRunNow={runNow}
      onExport={exportCampaign}
      onDelete={deleteCampaign}
    />}
    {campaignsTab && <LinkedInCampaigns
      token={token}
      campaigns={campaigns}
      selectedId={selectedId}
      selectedCampaign={selectedCampaign}
      leads={campaignLeads}
      total={campaignTotal}
      page={campaignPage}
      pageSize={pageSize}
      onPage={setCampaignPage}
      search={campaignSearch}
      formStatus={campaignFormStatus}
      emailStatus={campaignEmailStatus}
      relevance={campaignRelevance}
      industry={campaignIndustry}
      onRelevance={value => { setCampaignRelevance(value); setCampaignPage(1) }}
      onIndustry={value => { setCampaignIndustry(value); setCampaignPage(1) }}
      onMarkLead={markLead}
      profileOptions={profileOptions}
      profiles={campaignProfiles}
      onProfiles={values => { setCampaignProfiles(values); setCampaignPage(1) }}
      onRefresh={async () => {
        const list = await loadOverview()
        if (selectedId) await loadCampaignLeads(selectedId)
        else if (list[0]) setSelectedId(list[0].id)
      }}
      onSelect={selectCampaign}
      onSearch={value => { setCampaignSearch(value); setCampaignPage(1) }}
      onFormStatus={value => { setCampaignFormStatus(value); setCampaignPage(1) }}
      onEmailStatus={value => { setCampaignEmailStatus(value); setCampaignPage(1) }}
      onRetry={retry}
      onCancel={cancel}
      onSchedule={toggleSchedule}
      onRunNow={runNow}
      onExport={exportSelectedCampaign}
      onEditCampaign={campaign => setEditingCampaignId(campaign.id)}
      onDelete={deleteCampaign}
    />}
    {tab === 'linkedin-report' && <LinkedInReportPage key={brand} token={token} brand={brand} campaigns={brandCampaigns} />}
    {tab === 'linkedin-leads' && <LinkedInLeads
      key={brand}
      token={token}
      brand={brand}
      campaigns={brandCampaigns}
      leads={allLeads}
      total={allTotal}
      page={page}
      pageSize={pageSize}
      search={search}
      campaignId={campaignFilter}
      profileOptions={profileOptions}
      profiles={allProfiles}
      onProfiles={values => { setAllProfiles(values); setPage(1) }}
      formStatus={formStatus}
      emailStatus={emailStatus}
      relevance={relevance}
      industry={industry}
      onRelevance={value => { setRelevance(value); setPage(1) }}
      onIndustry={value => { setIndustry(value); setPage(1) }}
      onMarkLead={markLead}
      fromDate={fromDate}
      toDate={toDate}
      onSearch={value => { setSearch(value); setPage(1) }}
      onCampaignId={value => { setCampaignFilter(value); setAllProfiles([]); setPage(1) }}
      onFormStatus={value => { setFormStatus(value); setPage(1) }}
      onEmailStatus={value => { setEmailStatus(value); setPage(1) }}
      onFromDate={value => { setFromDate(value); setPage(1) }}
      onToDate={value => { setToDate(value); setPage(1) }}
      onPage={setPage}
      onExport={exportLeads}
      onReleased={() => { loadOverview(); loadAllLeads(page) }}
    />}
    {editingCampaign && <EditCampaignForm
      campaign={editingCampaign}
      config={brandConfig(config, campaignBrand(editingCampaign), brands)}
      onClose={() => setEditingCampaignId('')}
      onSubmit={payload => editCampaign(editingCampaign.id, payload)}
    />}
    {resumingCampaign && <ResumeCampaignForm
      campaign={resumingCampaign}
      config={brandConfig(config, campaignBrand(resumingCampaign), brands)}
      onClose={() => setResumingCampaignId('')}
      onSubmit={payload => resumeCampaign(resumingCampaign, payload)}
    />}
    {showForm && <LinkedInCampaignForm
      config={config}
      brands={brands}
      onAddBrand={async payload => { const added = await linkedinService.createBrand(token, payload); onBrandAdded(added); return added }}
      defaultBrand={tab === 'linkedin-leads' || tab === 'linkedin-report' ? brand : 'socialchamps'}
      loading={creating}
      error={formError}
      onClose={() => onShowForm(false)}
      onSubmit={createCampaign}
    />}
  </>
}
