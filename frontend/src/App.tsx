import { useEffect, useMemo, useState } from 'react'
import { getCitiesOfState, getCountries, getStatesOfCountry, type ICity, type ICountry, type IState } from '@countrystatecity/countries-browser'
import { Activity, Building2, CircleHelp, Download, Globe2, LayoutDashboard, LoaderCircle, LogOut, Plus, RefreshCw, Search, ShieldCheck, Users } from 'lucide-react'

const API = '/leadpilot/api'
const TOKEN_KEY = 'leadpilot_token'
const DEFAULT_COUNTRY_CODE = 'IN'
const DEFAULT_STATE_CODE = 'MH'
const DEFAULT_CITY_NAME = 'Pune'

type User = { id: string; name: string; email: string }
type Campaign = {
  id: string
  authorized_outreach?: boolean
  auto_submit?: boolean
  name: string
  category?: string
  subcategory?: string
  branch?: string
  query: string
  country?: string
  state?: string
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
  submit_page_message?: string
  form_qualification_status?: string
  form_qualification_detail?: string
  captcha_detected?: boolean
  generated_message?: string
  ai_message_status?: string
  ai_message_error?: string
  form_fields_filled?: string[]
  form_fields_missing?: string[]
}

type SubcategoryOption = { id: string; label: string; gcid?: string }
type CategoryOption = { id: string; label: string; subcategories: SubcategoryOption[] }
type AppConfig = {
  categories?: CategoryOption[]
  default_provider?: string
  gemini_configured?: boolean
  lead_submit_timeout_seconds?: number
  default_ai_prompt?: string
}

const FALLBACK_CATEGORIES: CategoryOption[] = [
  {
    id: 'Health',
    label: 'Health',
    subcategories: [{ id: 'gcid:dentist', label: 'Dentist' }],
  },
]

function campaignCategoryLabel(c?: Campaign) {
  if (!c) return ''
  if (c.subcategory && c.category) return `${c.category} › ${c.subcategory}`
  return c.subcategory || c.category || c.branch || c.query || ''
}

function campaignLocationLabel(c?: Campaign) {
  if (!c) return ''
  return [c.city, c.state, c.country].filter(Boolean).join(', ') || c.city || ''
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
  const [countries, setCountries] = useState<ICountry[]>([])
  const [states, setStates] = useState<IState[]>([])
  const [cities, setCities] = useState<ICity[]>([])
  const [locationLoading, setLocationLoading] = useState(false)

  const categories = config.categories?.length ? config.categories : FALLBACK_CATEGORIES
  const defaultAiPrompt = config.default_ai_prompt || ''

  const defaultCategory = categories[0]
  const defaultSub = defaultCategory?.subcategories?.[0]

  const initialForm = {
    name: '',
    category: defaultCategory?.id || '',
    subcategory: defaultSub?.id || '',
    query: '',
    countryCode: DEFAULT_COUNTRY_CODE,
    stateCode: DEFAULT_STATE_CODE,
    country: 'India',
    state: 'Maharashtra',
    city: DEFAULT_CITY_NAME,
    ai_prompt: defaultAiPrompt,
    provider: 'apify',
    limit: 25,
    auto_submit: true,
    authorized_outreach: false,
    sender_name: '',
    sender_email: '',
    sender_phone: '',
    sender_company: '',
    sender_website: '',
    message_subject: 'Business enquiry',
    message_template: '',
  }
  const [form, setForm] = useState(initialForm)
  const [tab, setTab] = useState<'campaigns' | 'leads'>('campaigns')

  const selectedCategory = categories.find(c => c.id === form.category) || categories[0]
  const subcategories = selectedCategory?.subcategories || []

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
      ; (async () => {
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
        const conf: AppConfig = await cfg.json()
        setConfig(conf)
        const cats = conf.categories?.length ? conf.categories : FALLBACK_CATEGORIES
        const cat = cats[0]
        const sub = cat?.subcategories?.[0]
        setForm(current => ({
          ...current,
          provider: 'apify',
          category: current.category || cat?.id || '',
          subcategory: current.subcategory || sub?.id || '',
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

  useEffect(() => {
    let cancelled = false
      ; (async () => {
        try {
          setLocationLoading(true)
          const list = await getCountries()
          if (cancelled) return
          const sorted = [...list].sort((a, b) => a.name.localeCompare(b.name))
          setCountries(sorted)
          const india = sorted.find(c => c.iso2 === DEFAULT_COUNTRY_CODE) || sorted[0]
          if (!india) return
          setForm(current => current.countryCode
            ? current
            : {
              ...current,
              countryCode: india.iso2,
              country: india.name,
            })
        } catch (err: any) {
          if (!cancelled) setError(err?.message || 'Could not load countries')
        } finally {
          if (!cancelled) setLocationLoading(false)
        }
      })()
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (!form.countryCode) return
    let cancelled = false
      ; (async () => {
        try {
          setLocationLoading(true)
          const list = await getStatesOfCountry(form.countryCode)
          if (cancelled) return
          const sorted = [...list].sort((a, b) => a.name.localeCompare(b.name))
          setStates(sorted)
          const preferred = sorted.find(s => s.iso2 === form.stateCode)
            || sorted.find(s => s.iso2 === DEFAULT_STATE_CODE && form.countryCode === DEFAULT_COUNTRY_CODE)
            || sorted[0]
          const nextStateCode = preferred?.iso2 || ''
          const nextStateName = preferred?.name || ''
          setForm(current => {
            if (current.countryCode !== form.countryCode) return current
            if (preferred && current.stateCode === preferred.iso2 && current.state === preferred.name) return current
            return {
              ...current,
              stateCode: nextStateCode,
              state: nextStateName,
              city: current.stateCode === nextStateCode ? current.city : '',
            }
          })
        } catch (err: any) {
          if (!cancelled) {
            setStates([])
            setError(err?.message || 'Could not load states')
          }
        } finally {
          if (!cancelled) setLocationLoading(false)
        }
      })()
    return () => { cancelled = true }
  }, [form.countryCode])

  useEffect(() => {
    if (!form.countryCode || !form.stateCode) {
      setCities([])
      return
    }
    let cancelled = false
      ; (async () => {
        try {
          setLocationLoading(true)
          const list = await getCitiesOfState(form.countryCode, form.stateCode)
          if (cancelled) return
          const sorted = [...list].sort((a, b) => a.name.localeCompare(b.name))
          setCities(sorted)
          const preferred = sorted.find(c => c.name === form.city)
            || sorted.find(c => c.name === DEFAULT_CITY_NAME && form.stateCode === DEFAULT_STATE_CODE)
            || sorted[0]
          setForm(current => {
            if (current.countryCode !== form.countryCode || current.stateCode !== form.stateCode) return current
            const nextCity = preferred?.name || ''
            if (current.city === nextCity) return current
            return { ...current, city: nextCity }
          })
        } catch (err: any) {
          if (!cancelled) {
            setCities([])
            setError(err?.message || 'Could not load cities')
          }
        } finally {
          if (!cancelled) setLocationLoading(false)
        }
      })()
    return () => { cancelled = true }
  }, [form.countryCode, form.stateCode])

  const allLeads = useMemo(() => campaigns.reduce((n, c) => n + (c.saved || 0), 0), [campaigns])

  function onCategoryChange(categoryId: string) {
    const cat = categories.find(c => c.id === categoryId) || categories[0]
    const firstSub = cat?.subcategories?.[0]
    setForm(current => ({
      ...current,
      category: cat?.id || '',
      subcategory: firstSub?.id || '',
    }))
  }

  function onCountryChange(countryCode: string) {
    const country = countries.find(c => c.iso2 === countryCode)
    setForm(current => ({
      ...current,
      countryCode,
      country: country?.name || '',
      stateCode: '',
      state: '',
      city: '',
    }))
  }

  function onStateChange(stateCode: string) {
    const state = states.find(s => s.iso2 === stateCode)
    setForm(current => ({
      ...current,
      stateCode,
      state: state?.name || '',
      city: '',
    }))
  }

  async function create(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const { countryCode: _countryCode, stateCode: _stateCode, ...campaignPayload } = form
      const r = await fetch(`${API}/campaigns`, {
        method: 'POST',
        headers: authHeaders(token),
        body: JSON.stringify(campaignPayload),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not create campaign')
      setShowForm(false)
      setForm({
        ...initialForm,
        category: form.category,
        subcategory: form.subcategory,
        countryCode: form.countryCode,
        stateCode: form.stateCode,
        country: form.country,
        state: form.state,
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
        {campaigns.length === 0 ? <div className="empty"><div className="emptyIcon"><Search size={24} /></div><h3>No campaigns yet</h3><p>Create your first campaign with category, location, and AI prompt.</p><button className="primary" onClick={() => setShowForm(true)}><Plus size={16} /> Create campaign</button></div> : <div className="campaignItems">{campaigns.map(c => <div key={c.id} className="campaignItem">
          <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
          <small>{campaignCategoryLabel(c)} · {campaignLocationLabel(c)}</small>
          <span className="campaignItemBottom"><span>{c.saved || 0} leads</span><button type="button" className="secondary" onClick={() => selectCampaign(c.id)}>View leads →</button></span>
          {c.auto_submit && <div className="campaignAuthorization"><span className={`pill ${c.authorized_outreach ? 'completed' : 'queued'}`}>{c.authorized_outreach ? 'Outreach authorized' : 'Authorization required'}</span><button type="button" className="secondary" onClick={() => updateAuthorization(c)}>{c.authorized_outreach ? 'Revoke authorization' : 'Authorize existing campaign'}</button></div>}
          {c.error && <small className="errorText">{c.error}</small>}
        </div>)}</div>}
      </section> : <div className="campaignWorkspace">
        <section className="panel campaignListPanel">
          <div className="panelHead"><div><h2>Campaigns</h2><p>Select a campaign to view its leads.</p></div><button className="secondary" onClick={load}><RefreshCw size={15} /> Refresh</button></div>
          {campaigns.length === 0 ? <div className="empty"><h3>No campaigns yet</h3><p>Create a campaign first.</p></div> : <div className="campaignItems">{campaigns.map(c => <button type="button" key={c.id} onClick={() => setSelected(c.id)} className={`campaignItem ${selected === c.id ? 'selected' : ''}`}>
            <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
            <small>{campaignCategoryLabel(c)} · {campaignLocationLabel(c)}</small>
            <span className="campaignItemBottom"><span>{c.saved || 0} leads</span><span>View leads →</span></span>
            {c.auto_submit && <small className="sub">{c.authorized_outreach ? 'Outreach authorized' : 'Authorization required — manage in Campaigns'}</small>}
            {c.error && <small className="errorText">{c.error}</small>}
          </button>)}</div>}
        </section>
        <section className="panel campaignLeadsPanel">
          <div className="panelHead"><div><h2>{selectedCampaign ? `${selectedCampaign.name} · Leads` : 'Campaign leads'}</h2><p>{selectedCampaign ? `${campaignCategoryLabel(selectedCampaign)} in ${campaignLocationLabel(selectedCampaign)} · ${leads.length} leads` : 'Choose a campaign from the left to view its leads.'}</p></div>{selectedCampaign && <button className="secondary" onClick={() => exportExcel(selectedCampaign.id)}><Download size={15} /> Export Excel</button>}</div>
          {selectedCampaign ? <LeadTable leads={leads} /> : <div className="empty compact"><Building2 size={24} /><h3>No campaign selected</h3><p>Choose a campaign from the left.</p></div>}
        </section>
      </div>}
      <footer><CircleHelp size={14} /> LeadPilot collects publicly available business information. Each lead submit has a {Math.round((config.lead_submit_timeout_seconds || 300) / 60)}-minute timeout.</footer>
    </main>
    {showForm && <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) setShowForm(false) }}><form className="modal" onSubmit={create}><div className="modalHead"><div><span className="eyebrow">NEW WORKFLOW</span><h2>Create campaign</h2></div><button type="button" className="close" onClick={() => setShowForm(false)}>×</button></div>
      <label>Campaign name<input required minLength={2} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="Pune dentist outreach" /></label>
      <div className="two">
        <label>Category
          <select required value={form.category} onChange={e => onCategoryChange(e.target.value)}>
            {categories.map(cat => <option key={cat.id} value={cat.id}>{cat.label}</option>)}
          </select>
        </label>
        <label>Subcategory
          <select required value={form.subcategory} onChange={e => setForm({ ...form, subcategory: e.target.value })}>
            {subcategories.map(sub => <option key={sub.id} value={sub.id}>{sub.label}</option>)}
          </select>
        </label>
      </div>
      <div className="three">
        <label>Country
          <select required value={form.countryCode} onChange={e => onCountryChange(e.target.value)} disabled={locationLoading && !countries.length}>
            {!countries.length && <option value="">Loading countries…</option>}
            {countries.map(country => <option key={country.iso2} value={country.iso2}>{country.name}</option>)}
          </select>
        </label>
        <label>State
          <select required value={form.stateCode} onChange={e => onStateChange(e.target.value)} disabled={!form.countryCode || !states.length}>
            {!states.length && <option value="">{locationLoading ? 'Loading states…' : 'No states found'}</option>}
            {states.map(st => <option key={st.iso2} value={st.iso2}>{st.name}</option>)}
          </select>
        </label>
        <label>City
          <select required value={form.city} onChange={e => setForm({ ...form, city: e.target.value })} disabled={!form.stateCode || !cities.length}>
            {!cities.length && <option value="">{locationLoading ? 'Loading cities…' : 'No cities found'}</option>}
            {cities.map(city => <option key={`${city.id}-${city.name}`} value={city.name}>{city.name}</option>)}
          </select>
        </label>
      </div>
      <label>AI prompt for campaign messages
        <textarea
          className="aiPromptField"
          required
          rows={12}
          value={form.ai_prompt}
          onChange={e => setForm({ ...form, ai_prompt: e.target.value })}
          placeholder="Loading default GoVISIBLE prompt…"
        />

      </label>
      <label>Search refinement<input required minLength={2} value={form.query} onChange={e => setForm({ ...form, query: e.target.value })} placeholder="e.g. dental clinics" /><small className="sub">Used for discovery as “{'{query}'} in {'{city}'}”.</small></label>
      <label>Maximum leads<select required value={form.limit} onChange={e => setForm({ ...form, limit: Number(e.target.value) })}><option value={1}>1 (quick test)</option><option value={5}>5</option><option value={10}>10</option><option value={25}>25</option><option value={50}>50</option><option value={100}>100</option></select></label>
      <label className="checkline"><input type="checkbox" checked={form.auto_submit} onChange={e => setForm({ ...form, auto_submit: e.target.checked })} required /> Enable automatic contact-form submission for this campaign</label>
      {form.auto_submit && <div className="submissionFields">
        <div className="note"><ShieldCheck size={16} /> Only enable this for outreach you are authorized to send. Each lead times out after 5 minutes. CAPTCHA and unsupported forms are skipped.</div>
        <label className="checkline"><input type="checkbox" checked={form.authorized_outreach} onChange={e => setForm({ ...form, authorized_outreach: e.target.checked })} required /> I confirm that I am authorized to contact businesses in this campaign through their websites.</label>
        <label>Your name<input required value={form.sender_name} onChange={e => setForm({ ...form, sender_name: e.target.value })} placeholder="Your name" /></label>
        <label>Your email<input required type="email" value={form.sender_email} onChange={e => setForm({ ...form, sender_email: e.target.value })} placeholder="you@company.com" /></label>
        <div className="two"><label>Phone<input required value={form.sender_phone} onChange={e => setForm({ ...form, sender_phone: e.target.value })} placeholder="+91..." /></label><label>Company<input required value={form.sender_company} onChange={e => setForm({ ...form, sender_company: e.target.value })} placeholder="Your company" /></label></div>
        <label>Website<input required type="url" value={form.sender_website} onChange={e => setForm({ ...form, sender_website: e.target.value })} placeholder="https://..." /></label>
        <label>Message subject<input required value={form.message_subject} onChange={e => setForm({ ...form, message_subject: e.target.value })} /></label>
        <label>Fallback message template<textarea rows={4} value={form.message_template} onChange={e => setForm({ ...form, message_template: e.target.value })} placeholder="Optional — used only if Gemini is unavailable" /></label>
        <small className="muted">Optional. Tokens: {'{{business_name}}'} and {'{{city}}'}.</small>
      </div>}
      {!form.auto_submit && <div className="note"><ShieldCheck size={16} /> Automatic submission must be enabled to start a campaign.</div>}
      {error && <div className="error">{error}</div>}
      <button className="primary full" disabled={loading}>{loading ? <LoaderCircle className="spin" size={17} /> : <Plus size={17} />} {loading ? 'Starting campaign' : 'Start campaign'}</button>
    </form></div>}
  </div>
}

function submissionStatusLabel(status?: string) {
  if (status === 'confirmed') return 'Confirmed'
  if (status === 'attempted') return 'Attempted'
  if (status === 'needs_review') return 'Needs review'
  if (status === 'timeout') return 'Timed out'
  return (status || 'not requested').split('_').join(' ')
}

function submissionPillClass(status?: string) {
  if (['confirmed', 'submitted'].includes(status || '')) return 'completed'
  if (status === 'attempted') return 'queued'
  if ((status || '').includes('fail') || status === 'timeout') return 'failed'
  return 'queued'
}

function websiteHost(url?: string) {
  if (!url) return '—'
  try {
    return new URL(url).hostname
  } catch {
    return url
  }
}

function LeadTable({ leads }: { leads: Lead[] }) {
  if (!leads.length) return <div className="empty compact"><Building2 size={24} /><h3>No leads saved yet</h3><p>When a campaign completes, discovered businesses will appear here.</p></div>
  return (
    <div className="tableWrap">
      <table>
        <thead>
          <tr>
            <th>BUSINESS</th>
            <th>WEBSITE</th>
            <th>SUBMISSION STATUS</th>
            <th>SUBMIT PAGE MESSAGE / ERROR</th>
            <th>CRAWL</th>
          </tr>
        </thead>
        <tbody>
          {leads.map(l => (
            <tr key={l.id}>
              <td><b>{l.name}</b></td>
              <td>{l.website ? <a href={l.website} target="_blank" rel="noreferrer">{websiteHost(l.website)}</a> : '—'}</td>
              <td>
                <span className={`pill ${submissionPillClass(l.form_submit_status)}`}>
                  {submissionStatusLabel(l.form_submit_status)}
                </span>
              </td>
              <td>
                <small className="sub">
                  {l.submit_page_message || l.form_submit_message || '—'}
                </small>
              </td>
              <td>
                <span className={`pill ${l.crawl_status === 'completed' ? 'completed' : 'failed'}`}>
                  {l.crawl_status || '—'}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
