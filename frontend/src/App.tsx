import { useEffect, useMemo, useState } from 'react'
import { Activity, Building2, CircleHelp, Download, Globe2, LayoutDashboard, LoaderCircle, LogOut, Plus, RefreshCw, Search, ShieldCheck, Users } from 'lucide-react'

const API = '/api'
const TOKEN_KEY = 'leadpilot_token'

type User = { id: string; name: string; email: string }
type Campaign = {
  id: string
  authorized_outreach?: boolean
  auto_submit?: boolean
  name: string
  branch?: string
  query: string
  city: string
  ai_prompt?: string
  provider: string
  limit: number
  status: string
  processed: number
  found: number
  saved: number
  error?: string
  created_at: string
}
type Lead = {
  id: string
  name: string
  website: string
  phone: string
  emails: string[]
  phones: string[]
  address: string
  category: string
  contact_page: string
  has_contact_form: boolean
  crawl_status: string
  campaign_id: string
  form_submit_status: string
  form_submit_message: string
  form_qualification_status?: string
  form_qualification_detail?: string
  captcha_detected?: boolean
  generated_message?: string
  ai_message_status?: string
  ai_message_error?: string
  form_fields_filled?: string[]
  form_fields_missing?: string[]
}

type BranchOption = { id: string; label: string }
type AppConfig = {
  branches?: BranchOption[] | string[]
  cities?: string[]
  default_provider?: string
  gemini_configured?: boolean
  lead_submit_timeout_seconds?: number
  default_ai_prompt?: string
}

const DEFAULT_CITIES = ['Pune', 'Mumbai', 'Delhi', 'Bengaluru', 'Hyderabad', 'Chennai', 'Kolkata', 'Ahmedabad', 'Jaipur', 'Surat', 'Lucknow', 'Chandigarh', 'Indore', 'Nagpur', 'Coimbatore']
const DEFAULT_BRANCHES: BranchOption[] = [
  { id: 'healthcare', label: 'Healthcare' },
  { id: 'retail', label: 'Retail' },
  { id: 'automobile', label: 'Automobile' },
  { id: 'it-software', label: 'IT & Software' },
  { id: 'education', label: 'Education' },
  { id: 'finance-banking', label: 'Finance & Banking' },
  { id: 'digital-marketing', label: 'Digital Marketing' },
  { id: 'construction', label: 'Construction' },
  { id: 'beauty-wellness', label: 'Beauty & Wellness' },
  { id: 'food-beverage', label: 'Food & Beverage' },
  { id: 'travel-tourism', label: 'Travel & Tourism' },
  { id: 'logistics-transportation', label: 'Logistics & Transportation' },
  { id: 'media-entertainment', label: 'Media & Entertainment' },
  { id: 'e-commerce', label: 'E-commerce' },
  { id: 'telecommunications', label: 'Telecommunications' },
  { id: 'insurance', label: 'Insurance' },
]

function normalizeBranches(raw?: BranchOption[] | string[]): BranchOption[] {
  if (!raw?.length) return DEFAULT_BRANCHES
  return raw.map(item => typeof item === 'string'
    ? (DEFAULT_BRANCHES.find(b => b.id === item) || { id: item, label: item })
    : item)
}

function branchLabel(id?: string, options: BranchOption[] = DEFAULT_BRANCHES) {
  if (!id) return ''
  return options.find(b => b.id === id)?.label || id
}

function authHeaders(token: string, json = true): HeadersInit {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` }
  if (json) headers['Content-Type'] = 'application/json'
  return headers
}

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) || '')
  const [user, setUser] = useState<User | null>(null)
  const [authChecking, setAuthChecking] = useState(!!localStorage.getItem(TOKEN_KEY))
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login')
  const [authForm, setAuthForm] = useState({ name: '', email: '', password: '' })
  const [authLoading, setAuthLoading] = useState(false)
  const [authError, setAuthError] = useState('')

  const [campaigns, setCampaigns] = useState<Campaign[]>([])
  const [leads, setLeads] = useState<Lead[]>([])
  const [selected, setSelected] = useState('')
  const [health, setHealth] = useState<any>(null)
  const [config, setConfig] = useState<AppConfig>({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const cities = config.cities?.length ? config.cities : DEFAULT_CITIES
  const branches = normalizeBranches(config.branches)
  const defaultAiPrompt = config.default_ai_prompt || ''
  const initialForm = {
    name: '',
    branch: 'healthcare',
    query: '',
    city: cities[0] || 'Pune',
    ai_prompt: defaultAiPrompt,
    provider: 'apify',
    limit: 25,
    auto_submit: false,
    authorized_outreach: false,
    sender_name: '',
    sender_email: '',
    sender_phone: '',
    sender_company: '',
    sender_website: '',
    message_subject: 'Business enquiry',
    website_url: '',
    message_template: 'Hello {{business_name}} team,\n\nI came across your business and would like to discuss a potential collaboration. Please let me know the appropriate person to contact.\n\nRegards',
  }
  const [form, setForm] = useState(initialForm)
  const [tab, setTab] = useState<'campaigns' | 'leads'>('campaigns')

  function logout() {
    localStorage.removeItem(TOKEN_KEY)
    setToken('')
    setUser(null)
    setCampaigns([])
    setLeads([])
    setSelected('')
    setError('')
  }

  async function handleAuth(e: React.FormEvent) {
    e.preventDefault()
    setAuthError('')
    setAuthLoading(true)
    try {
      const endpoint = authMode === 'login' ? '/auth/login' : '/auth/register'
      const body = authMode === 'login'
        ? { email: authForm.email, password: authForm.password }
        : { name: authForm.name, email: authForm.email, password: authForm.password }
      const response = await fetch(`${API}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Authentication failed')
      localStorage.setItem(TOKEN_KEY, data.token)
      setToken(data.token)
      setUser(data.user)
      setAuthForm({ name: '', email: '', password: '' })
    } catch (err: any) {
      setAuthError(err.message || 'Authentication failed')
    } finally {
      setAuthLoading(false)
    }
  }

  useEffect(() => {
    if (!token) {
      setAuthChecking(false)
      return
    }
    let cancelled = false
    ;(async () => {
      try {
        const response = await fetch(`${API}/auth/me`, { headers: authHeaders(token, false) })
        if (!response.ok) throw new Error('Session expired')
        const me = await response.json()
        if (!cancelled) setUser(me)
      } catch {
        if (!cancelled) logout()
      } finally {
        if (!cancelled) setAuthChecking(false)
      }
    })()
    return () => { cancelled = true }
  }, [token])

  async function load() {
    if (!token) return
    try {
      const [c, h, cfg] = await Promise.all([
        fetch(`${API}/campaigns`, { headers: authHeaders(token, false) }),
        fetch(`${API}/health`),
        fetch(`${API}/config`),
      ])
      if (c.status === 401) {
        logout()
        return
      }
      if (!c.ok) throw new Error('Backend is not responding')
      const cs = await c.json()
      setCampaigns(cs)
      setHealth(await h.json())
      if (cfg.ok) {
        const conf = await cfg.json()
        setConfig(conf)
        setForm(current => ({
          ...current,
          provider: 'apify',
          city: current.city || (conf.cities?.[0] || 'Pune'),
          ai_prompt: current.ai_prompt || conf.default_ai_prompt || '',
        }))
      }

      if (tab === 'leads') {
        const activeId = selected || cs[0]?.id || ''
        if (!selected && activeId) setSelected(activeId)
        if (activeId) {
          const lr = await fetch(`${API}/campaigns/${activeId}/leads`, { headers: authHeaders(token, false) })
          if (lr.ok) setLeads(await lr.json())
          else setLeads([])
        } else {
          setLeads([])
        }
      } else {
        setLeads([])
      }
    } catch (e: any) {
      setError(e.message)
    }
  }

  useEffect(() => {
    if (token && user) load()
  }, [selected, tab, token, user])

  const allLeads = useMemo(() => campaigns.reduce((n, c) => n + (c.saved || 0), 0), [campaigns])

  async function create(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const r = await fetch(`${API}/campaigns`, {
        method: 'POST',
        headers: authHeaders(token),
        body: JSON.stringify(form),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not create campaign')
      setShowForm(false)
      setForm({
        ...initialForm,
        branch: form.branch,
        city: form.city,
        provider: 'apify',
        ai_prompt: config.default_ai_prompt || '',
      })
      setSelected(data.id)
      await load()
    } catch (e: any) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  async function updateAuthorization(campaign: Campaign) {
    const nextValue = !campaign.authorized_outreach
    if (nextValue && !campaign.auto_submit) {
      setError('Automatic form submission is disabled for this campaign. It cannot be authorized.')
      return
    }
    const confirmed = window.confirm(
      nextValue
        ? `Confirm that you are authorized to contact businesses through websites in campaign "${campaign.name}".`
        : `Revoke outreach authorization for campaign "${campaign.name}"?`
    )
    if (!confirmed) return
    try {
      const response = await fetch(`${API}/campaigns/${campaign.id}/authorization`, {
        method: 'PATCH',
        headers: authHeaders(token),
        body: JSON.stringify({ authorized: nextValue }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Could not update campaign authorization')
      setCampaigns(current => current.map(item =>
        item.id === campaign.id ? { ...item, authorized_outreach: nextValue } : item
      ))
      setError('')
    } catch (e: any) {
      setError(e.message)
    }
  }

  function selectCampaign(id: string) {
    setSelected(id)
    setTab('leads')
  }

  function showAllLeads() {
    if (!selected && campaigns.length) setSelected(campaigns[0].id)
    setTab('leads')
  }

  async function exportExcel(campaignId?: string) {
    try {
      const endpoint = campaignId
        ? `${API}/campaigns/${campaignId}/leads/export.xlsx`
        : `${API}/leads/export.xlsx`
      const response = await fetch(endpoint, { headers: authHeaders(token, false) })
      if (!response.ok) throw new Error('Could not export Excel file')
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = campaignId ? 'campaign-leads.xlsx' : 'leadpilot-all-leads.xlsx'
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (e: any) {
      setError(e.message || 'Excel export failed')
    }
  }

  if (authChecking) {
    return <div className="authShell"><div className="authCard muted"><LoaderCircle className="spin" size={22} /> Checking session…</div></div>
  }

  if (!token || !user) {
    return (
      <div className="authShell">
        <form className="authCard" onSubmit={handleAuth}>
          <div className="brand authBrand">
            <div className="brandIcon"><Activity size={20} /></div>
            <div><b>LeadPilot</b><small>YOUR CAMPAIGN DASHBOARD</small></div>
          </div>
          <h1>{authMode === 'login' ? 'Sign in' : 'Create account'}</h1>
          <p className="authSub">Access your own campaigns, leads, and Excel exports.</p>
          {authMode === 'register' && (
            <label>Full name
              <input required minLength={2} value={authForm.name} onChange={e => setAuthForm({ ...authForm, name: e.target.value })} placeholder="Your name" />
            </label>
          )}
          <label>Email
            <input required type="email" value={authForm.email} onChange={e => setAuthForm({ ...authForm, email: e.target.value })} placeholder="you@company.com" />
          </label>
          <label>Password
            <input required minLength={6} type="password" value={authForm.password} onChange={e => setAuthForm({ ...authForm, password: e.target.value })} placeholder="At least 6 characters" />
          </label>
          {authError && <div className="error">{authError}</div>}
          <button className="primary full" disabled={authLoading}>
            {authLoading ? <LoaderCircle className="spin" size={17} /> : null}
            {authLoading ? 'Please wait…' : authMode === 'login' ? 'Sign in' : 'Register'}
          </button>
          <button type="button" className="linkBtn" onClick={() => { setAuthMode(authMode === 'login' ? 'register' : 'login'); setAuthError('') }}>
            {authMode === 'login' ? 'Need an account? Register' : 'Already registered? Sign in'}
          </button>
        </form>
      </div>
    )
  }

  const selectedCampaign = campaigns.find(c => c.id === selected)
  return <div className="shell">
    <aside className="sidebar"><div className="brand"><div className="brandIcon"><Activity size={20} /></div><div><b>LeadPilot</b><small>LEAD INTELLIGENCE</small></div></div>
      <div className="navLabel">WORKSPACE</div>
      <button className={`nav ${tab === 'campaigns' ? 'active' : ''}`} onClick={() => setTab('campaigns')}><LayoutDashboard size={17} /> Campaigns</button>
      <button className={`nav ${tab === 'leads' ? 'active' : ''}`} onClick={showAllLeads}><Users size={17} /> All leads</button>
      <div className="sidebarBottom">
        <div className="safe"><ShieldCheck size={17} /><div><b>{user.name}</b><small>{user.email}</small></div></div>
        <button type="button" className="nav logoutNav" onClick={logout}><LogOut size={17} /> Sign out</button>
        <small className="muted">LeadPilot · {Math.round((config.lead_submit_timeout_seconds || 300) / 60)} min / lead</small>
      </div>
    </aside>
    <main className="main">
      <header className="topbar"><div><span className="eyebrow">LEAD GENERATION</span><h1>{tab === 'campaigns' ? 'Campaign workspace' : 'Lead directory'}</h1></div><div className="topActions"><span className={`statusDot ${health?.mongodb === 'connected' ? 'ok' : 'bad'}`}></span><span className="connection">{health?.mongodb === 'connected' ? 'MongoDB connected' : 'MongoDB unavailable'}</span><button className="iconBtn" onClick={load} title="Refresh"><RefreshCw size={17} /></button><button className="primary" onClick={() => setShowForm(true)}><Plus size={17} /> New campaign</button></div></header>
      {error && <div className="error">{error}</div>}
      <section className="stats"><div className="stat"><span>Campaigns</span><strong>{campaigns.length}</strong><small><LayoutDashboard size={14} /> Your campaigns</small></div><div className="stat"><span>Leads saved</span><strong>{allLeads}</strong><small><Users size={14} /> Across campaigns</small></div><div className="stat"><span>Active campaigns</span><strong>{campaigns.filter(c => ['running', 'queued', 'processing_submissions'].includes(c.status)).length}</strong><small><Activity size={14} /> Processing now</small></div><div className="stat"><span>Provider status</span><strong className="providerValue">{health?.providers?.apify ? 'Apify' : 'Not configured'}</strong><small><Globe2 size={14} /> API credentials</small></div></section>
      {tab === 'campaigns' ? <section className="panel campaignListPanel">
        <div className="panelHead"><div><h2>Campaigns</h2><p>Only campaigns you created appear here.</p></div><button className="secondary" onClick={load}><RefreshCw size={15} /> Refresh</button></div>
        {campaigns.length === 0 ? <div className="empty"><div className="emptyIcon"><Search size={24} /></div><h3>No campaigns yet</h3><p>Create your first campaign with branch, location, and AI prompt.</p><button className="primary" onClick={() => setShowForm(true)}><Plus size={16} /> Create campaign</button></div> : <div className="campaignItems">{campaigns.map(c => <div key={c.id} className="campaignItem">
          <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
          <small>{branchLabel(c.branch, branches) || c.query} · {c.city}</small>
          <span className="campaignItemBottom"><span>{c.saved || 0} leads</span><button type="button" className="secondary" onClick={() => selectCampaign(c.id)}>View leads →</button></span>
          {c.auto_submit && <div className="campaignAuthorization"><span className={`pill ${c.authorized_outreach ? 'completed' : 'queued'}`}>{c.authorized_outreach ? 'Outreach authorized' : 'Authorization required'}</span><button type="button" className="secondary" onClick={() => updateAuthorization(c)}>{c.authorized_outreach ? 'Revoke authorization' : 'Authorize existing campaign'}</button></div>}
          {c.error && <small className="errorText">{c.error}</small>}
        </div>)}</div>}
      </section> : <div className="campaignWorkspace">
        <section className="panel campaignListPanel">
          <div className="panelHead"><div><h2>Campaigns</h2><p>Select a campaign to view its leads.</p></div><button className="secondary" onClick={load}><RefreshCw size={15} /> Refresh</button></div>
          {campaigns.length === 0 ? <div className="empty"><h3>No campaigns yet</h3><p>Create a campaign first.</p></div> : <div className="campaignItems">{campaigns.map(c => <button type="button" key={c.id} onClick={() => setSelected(c.id)} className={`campaignItem ${selected === c.id ? 'selected' : ''}`}>
            <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
            <small>{branchLabel(c.branch, branches) || c.query} · {c.city}</small>
            <span className="campaignItemBottom"><span>{c.saved || 0} leads</span><span>View leads →</span></span>
            {c.auto_submit && <small className="sub">{c.authorized_outreach ? 'Outreach authorized' : 'Authorization required — manage in Campaigns'}</small>}
            {c.error && <small className="errorText">{c.error}</small>}
          </button>)}</div>}
        </section>
        <section className="panel campaignLeadsPanel">
          <div className="panelHead"><div><h2>{selectedCampaign ? `${selectedCampaign.name} · Leads` : 'Campaign leads'}</h2><p>{selectedCampaign ? `${branchLabel(selectedCampaign.branch, branches) || selectedCampaign.query} in ${selectedCampaign.city} · ${leads.length} leads` : 'Choose a campaign from the left to view its leads.'}</p></div>{selectedCampaign && <button className="secondary" onClick={() => exportExcel(selectedCampaign.id)}><Download size={15} /> Export Excel</button>}</div>
          {selectedCampaign ? <LeadTable leads={leads} /> : <div className="empty compact"><Building2 size={24} /><h3>No campaign selected</h3><p>Choose a campaign from the left.</p></div>}
        </section>
      </div>}
      <footer><CircleHelp size={14} /> LeadPilot collects publicly available business information. Each lead submit has a {Math.round((config.lead_submit_timeout_seconds || 300) / 60)}-minute timeout.</footer>
    </main>
    {showForm && <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) setShowForm(false) }}><form className="modal" onSubmit={create}><div className="modalHead"><div><span className="eyebrow">NEW WORKFLOW</span><h2>Create campaign</h2></div><button type="button" className="close" onClick={() => setShowForm(false)}>×</button></div>
      <label>Campaign name<input required minLength={2} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="Pune healthcare outreach" /></label>
      <div className="two">
        <label>Branch
          <select required value={form.branch} onChange={e => setForm({ ...form, branch: e.target.value })}>
            {branches.map(branch => <option key={branch.id} value={branch.id}>{branch.label}</option>)}
          </select>
        </label>
        <label>Location (city)
          <select required value={form.city} onChange={e => setForm({ ...form, city: e.target.value })}>
            {cities.map(city => <option key={city} value={city}>{city}</option>)}
          </select>
        </label>
      </div>
      <label>AI prompt for campaign messages
        <textarea
          className="aiPromptField"
          rows={12}
          value={form.ai_prompt}
          onChange={e => setForm({ ...form, ai_prompt: e.target.value })}
          placeholder="Loading default GoVISIBLE prompt…"
        />
        
      </label>
      <label>Search refinement (optional)<input value={form.query} onChange={e => setForm({ ...form, query: e.target.value })} placeholder="Leave blank to use branch default search" /><small className="sub">Optional override for discovery query. Example: dental clinics</small></label>
      <label>Direct website URL (optional)<input value={form.website_url} onChange={e => setForm({ ...form, website_url: e.target.value })} placeholder="https://example.com/contact" /><small className="sub">Enter a website URL to test that exact site directly. When provided, LeadPilot skips Apify discovery.</small></label>
      <label>Maximum leads<select value={form.limit} onChange={e => setForm({ ...form, limit: Number(e.target.value) })}><option value={1}>1 (quick test)</option><option value={5}>5</option><option value={10}>10</option><option value={25}>25</option><option value={50}>50</option><option value={100}>100</option></select></label>
      <label className="checkline"><input type="checkbox" checked={form.auto_submit} onChange={e => setForm({ ...form, auto_submit: e.target.checked })} /> Enable automatic contact-form submission for this campaign</label>
      {form.auto_submit && <div className="submissionFields">
        <div className="note"><ShieldCheck size={16} /> Only enable this for outreach you are authorized to send. Each lead times out after 5 minutes. CAPTCHA and unsupported forms are skipped.</div>
        <label className="checkline"><input type="checkbox" checked={form.authorized_outreach} onChange={e => setForm({ ...form, authorized_outreach: e.target.checked })} required /> I confirm that I am authorized to contact businesses in this campaign through their websites.</label>
        <label>Your name<input required value={form.sender_name} onChange={e => setForm({ ...form, sender_name: e.target.value })} placeholder="Your name" /></label>
        <label>Your email<input required type="email" value={form.sender_email} onChange={e => setForm({ ...form, sender_email: e.target.value })} placeholder="you@company.com" /></label>
        <div className="two"><label>Phone (optional)<input value={form.sender_phone} onChange={e => setForm({ ...form, sender_phone: e.target.value })} placeholder="+91..." /></label><label>Company (optional)<input value={form.sender_company} onChange={e => setForm({ ...form, sender_company: e.target.value })} placeholder="Your company" /></label></div>
        <label>Website (optional)<input value={form.sender_website} onChange={e => setForm({ ...form, sender_website: e.target.value })} placeholder="https://..." /></label>
        <label>Message subject<input value={form.message_subject} onChange={e => setForm({ ...form, message_subject: e.target.value })} /></label>
        <label>Fallback message template<textarea rows={4} value={form.message_template} onChange={e => setForm({ ...form, message_template: e.target.value })} /></label>
        <small className="muted">Fallback is used only if Gemini is unavailable. Tokens: {'{{business_name}}'} and {'{{city}}'}.</small>
      </div>}
      {!form.auto_submit && <div className="note"><ShieldCheck size={16} /> Form detection only. Turn on automatic submission to enable the submission workflow.</div>}
      {error && <div className="error">{error}</div>}
      <button className="primary full" disabled={loading}>{loading ? <LoaderCircle className="spin" size={17} /> : <Plus size={17} />} {loading ? 'Starting campaign' : 'Start campaign'}</button>
    </form></div>}
  </div>
}

function LeadTable({ leads }: { leads: Lead[] }) {
  if (!leads.length) return <div className="empty compact"><Building2 size={24} /><h3>No leads saved yet</h3><p>When a campaign completes, discovered businesses will appear here.</p></div>
  return <div className="tableWrap"><table><thead><tr><th>BUSINESS</th><th>CONTACT DETAILS</th><th>WEBSITE</th><th>FORM QUALIFICATION</th><th>SUBMISSION</th><th>FIELDS FILLED</th><th>CRAWL</th></tr></thead><tbody>{leads.map(l => <tr key={l.id}><td><b>{l.name}</b><small className="sub">{l.category || l.address}</small></td><td>{(l.emails || []).map(x => <small className="contact" key={x}>{x}</small>)}{(l.phones || []).map(x => <small className="contact" key={x}>{x}</small>)}</td><td>{l.website ? <a href={l.website} target="_blank" rel="noreferrer">{new URL(l.website).hostname}</a> : '—'}{l.contact_page && <small className="sub"><a href={l.contact_page} target="_blank" rel="noreferrer">Contact page ↗</a></small>}</td><td><span className={`pill ${l.form_qualification_status === 'qualified' || l.form_qualification_status === 'already_submitted' ? 'completed' : l.form_qualification_status === 'captcha_manual_review' || l.form_qualification_status === 'timeout' ? 'queued' : 'failed'}`}>{(l.form_qualification_status || (l.has_contact_form ? 'Detected (not qualified)' : 'Not detected')).split('_').join(' ')}</span>{l.form_qualification_detail && <small className="sub">{l.form_qualification_detail}</small>}</td><td><span className={`pill ${['confirmed', 'submitted'].includes(l.form_submit_status || '') ? 'completed' : (l.form_submit_status || '') === 'attempted' ? 'queued' : (l.form_submit_status || '').includes('fail') || l.form_submit_status === 'timeout' ? 'failed' : 'queued'}`}>{l.form_submit_status === 'confirmed' ? 'Confirmed' : l.form_submit_status === 'attempted' ? 'Attempted' : l.form_submit_status === 'needs_review' ? 'Needs review' : l.form_submit_status === 'timeout' ? 'Timed out' : (l.form_submit_status || 'not requested').split('_').join(' ')}</span>{l.form_submit_message && <small className="sub">{l.form_submit_message}</small>}{l.generated_message && <details className="aiMessage"><summary>View Gemini message · {l.ai_message_status || 'generated'}</summary><p>{l.generated_message}</p>{l.ai_message_error && <small className="sub">AI fallback: {l.ai_message_error}</small>}</details>}</td><td>{(l.form_fields_filled || []).length ? (l.form_fields_filled || []).map(x => <small className="contact" key={x}>{x}</small>) : <small className="sub">—</small>}{(l.form_fields_missing || []).length > 0 && <small className="sub">Missing: {(l.form_fields_missing || []).join('; ')}</small>}</td><td><span className={`pill ${l.crawl_status === 'completed' ? 'completed' : 'failed'}`}>{l.crawl_status}</span></td></tr>)}</tbody></table></div>
}
