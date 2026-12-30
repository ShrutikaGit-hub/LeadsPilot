import { useEffect, useMemo, useRef, useState } from 'react'
import { getCitiesOfState, getCountries, getStatesOfCountry, type ICity, type ICountry, type IState } from '@countrystatecity/countries-browser'
import { Activity, Building2, CircleHelp, Copy, Download, FileText, Globe2, LayoutDashboard, LoaderCircle, LogOut, MessageSquare, PieChart as PieChartIcon, Plus, RefreshCw, Search, ShieldCheck, Users, ChevronDown, Mail, Phone, ExternalLink } from 'lucide-react'
import LinkedInWorkspace, { type LinkedInTab } from './pages/linkedin/LinkedInWorkspace'
import { ExpandableText, OtherInfo, externalHref, hostLabel, type InfoLink } from './components/LeadCells'

const API = '/api'
const TOKEN_KEY = 'leadpilot_token'
const DEFAULT_COUNTRY_CODE = 'IN'
const DEFAULT_STATE_CODE = 'MH'
const DEFAULT_CITY_NAME = 'Pune'
const LEAD_LIMIT_OPTIONS = [1, 5, 10, 25, 50, 100, 500, 1000]

function LeadLimitOptions() {
  return <>{LEAD_LIMIT_OPTIONS.map(n => <option key={n} value={n}>{n === 1 ? '1 (quick test)' : n}</option>)}</>
}

type User = { id: string; name: string; email: string; role?: string; is_admin?: boolean }

function userIsAdmin(u?: User | null) {
  return Boolean(u?.is_admin || u?.role === 'admin' || u?.id === 'env-admin' || u?.id === 'admin')
}
type AdminUser = User & { campaigns: number; leads_saved: number; created_at?: string; last_campaign_at?: string }
type AdminCampaign = Campaign & {
  user_id?: string
  owner_name?: string
  owner_email?: string
  sender_name?: string
  sender_email?: string
  sender_company?: string
}
type AdminStats = { users: number; campaigns: number; active_campaigns: number; leads_saved: number }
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
  created_at?: string
  campaign_name?: string
  campaign_category?: string
  campaign_subcategory?: string
  campaign_city?: string
  campaign_state?: string
  campaign_country?: string
  campaign_created_at?: string
}

type ReportStatus = { status: string; label: string; count: number }
type LeadReport = { total: number; statuses: ReportStatus[] }
type UserTab = 'dashboard' | 'campaigns' | 'leads' | 'report' | 'admin' | LinkedInTab

function isLinkedInTab(tab: UserTab) {
  return tab === 'linkedin-dashboard' || tab === 'linkedin-campaigns' || tab === 'linkedin-leads' || tab === 'linkedin-campaign'
}

function pageTitle(tab: UserTab, isAdmin: boolean) {
  if (isAdmin) return 'Admin dashboard'
  if (tab === 'dashboard') return 'Website Dashboard'
  if (tab === 'campaigns') return 'All campaigns'
  if (tab === 'leads') return 'All leads'
  if (tab === 'report') return 'Report'
  if (tab === 'linkedin-dashboard') return 'LinkedIn Dashboard'
  if (tab === 'linkedin-campaigns' || tab === 'linkedin-campaign') return 'All campaigns'
  if (tab === 'linkedin-leads') return 'All leads'
  return 'Dashboard'
}

type SubcategoryOption = { id: string; label: string; gcid?: string }
type CategoryOption = { id: string; label: string; subcategories: SubcategoryOption[] }
type AppConfig = {
  categories?: CategoryOption[]
  default_provider?: string
  gemini_configured?: boolean
  lead_submit_timeout_seconds?: number
  default_ai_prompt?: string
  admin_login_configured?: boolean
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
  const [authMode, setAuthMode] = useState<'login' | 'register' | 'forgot' | 'reset'>('login')
  const [authForm, setAuthForm] = useState({ name: '', email: '', password: '', otp: '', confirm: '', role: 'user' as 'user' | 'admin' })
  const [authLoading, setAuthLoading] = useState(false)
  const [authError, setAuthError] = useState('')
  const [authInfo, setAuthInfo] = useState('')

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
  const [tab, setTab] = useState<UserTab>('dashboard')
  const [showLinkedInForm, setShowLinkedInForm] = useState(false)
  const [allUserLeads, setAllUserLeads] = useState<Lead[]>([])
  const [leadReport, setLeadReport] = useState<LeadReport>({ total: 0, statuses: [] })
  const [filterFromDate, setFilterFromDate] = useState('')
  const [filterToDate, setFilterToDate] = useState('')
  // "All leads" tab: multi-select campaigns + submission status.
  const [leadCampaignIds, setLeadCampaignIds] = useState<string[]>([])
  const [leadStatus, setLeadStatus] = useState('')
  // "All campaigns" tab: business-name search + submission status for the selected campaign's leads.
  const [campLeadSearch, setCampLeadSearch] = useState('')
  const [campLeadStatus, setCampLeadStatus] = useState('')
  const [promptCampaign, setPromptCampaign] = useState<Campaign | null>(null)
  const [duplicateSource, setDuplicateSource] = useState<Campaign | null>(null)
  const selectedCategory = categories.find(c => c.id === form.category) || categories[0]
  const subcategories = selectedCategory?.subcategories || []

  function logout() {
    localStorage.removeItem(TOKEN_KEY)
    setToken('')
    setUser(null)
    setCampaigns([])
    setLeads([])
    setSelected('')
    setAllUserLeads([])
    setLeadReport({ total: 0, statuses: [] })
    setFilterFromDate('')
    setFilterToDate('')
    setLeadCampaignIds([])
    setLeadStatus('')
    setCampLeadSearch('')
    setCampLeadStatus('')
    setError('')
    setShowLinkedInForm(false)
    setTab('dashboard')
  }

  function switchAuthMode(mode: typeof authMode) {
    setAuthMode(mode)
    setAuthError('')
    setAuthInfo('')
    setAuthForm(current => ({ ...current, password: '', otp: '', confirm: '' }))
  }

  async function postAuth(endpoint: string, body: object) {
    const response = await fetch(`${API}${endpoint}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail
      throw new Error(typeof detail === 'string' ? detail : 'Request failed')
    }
    return data
  }

  async function requestResetCode() {
    setAuthError('')
    setAuthInfo('')
    setAuthLoading(true)
    try {
      const data = await postAuth('/auth/forgot-password', { email: authForm.email })
      setAuthMode('reset')
      setAuthInfo(data.message || 'A 6-digit code has been sent to your email.')
    } catch (err: any) {
      setAuthError(err.message || 'Could not send reset code')
    } finally {
      setAuthLoading(false)
    }
  }

  async function handleAuth(e: React.FormEvent) {
    e.preventDefault()
    if (authMode === 'forgot') return requestResetCode()
    if (authMode === 'reset') {
      setAuthError('')
      setAuthInfo('')
      if (authForm.password !== authForm.confirm) {
        setAuthError('Passwords do not match.')
        return
      }
      setAuthLoading(true)
      try {
        const data = await postAuth('/auth/reset-password', {
          email: authForm.email, otp: authForm.otp.trim(), new_password: authForm.password,
        })
        switchAuthMode('login')
        setAuthInfo(data.message || 'Password updated. Please sign in.')
      } catch (err: any) {
        setAuthError(err.message || 'Could not reset password')
      } finally {
        setAuthLoading(false)
      }
      return
    }
    setAuthError('')
    setAuthInfo('')
    setAuthLoading(true)
    try {
      const endpoint = authMode === 'login' ? '/auth/login' : '/auth/register'
      const body = authMode === 'login'
        ? { email: authForm.email, password: authForm.password, role: authForm.role }
        : { name: authForm.name, email: authForm.email, password: authForm.password }
      const response = await fetch(`${API}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      const data = await response.json()
      if (!response.ok) {
        const detail = typeof data.detail === 'string' ? data.detail : 'Authentication failed'
        if (authMode === 'login' && authForm.role === 'admin' && detail === 'Invalid email or password.') {
          throw new Error('Admin login is not active on this server. Deploy the latest backend and set ADMIN_EMAIL / ADMIN_PASSWORD in the server .env, then restart.')
        }
        throw new Error(detail)
      }
      localStorage.setItem(TOKEN_KEY, data.token)
      setToken(data.token)
      setUser(data.user)
      setTab(userIsAdmin(data.user) ? 'admin' : 'dashboard')
      setAuthForm({ name: '', email: '', password: '', otp: '', confirm: '', role: 'user' })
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
          if (!cancelled) {
            setUser(me)
            if (userIsAdmin(me)) setTab('admin')
          }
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

      if (isLinkedInTab(tab)) {
        setLeads([])
        return
      }

      if (tab === 'campaigns') {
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

      if (tab === 'leads' || tab === 'report') {
        const params = new URLSearchParams()
        if (tab === 'leads') {
          if (leadCampaignIds.length) params.set('campaign_ids', leadCampaignIds.join(','))
          if (leadStatus) params.set('status', leadStatus)
        } else if (leadCampaignIds.length) {
          params.set('campaign_ids', leadCampaignIds.join(','))
        }
        if (filterFromDate) params.set('from_date', filterFromDate)
        if (filterToDate) params.set('to_date', filterToDate)
        const query = params.toString() ? `?${params}` : ''
        if (tab === 'leads') {
          const lr = await fetch(`${API}/leads${query}`, { headers: authHeaders(token, false) })
          if (lr.ok) setAllUserLeads(await lr.json())
          else setAllUserLeads([])
        } else {
          const rr = await fetch(`${API}/leads/report${query}`, { headers: authHeaders(token, false) })
          if (rr.ok) setLeadReport(await rr.json())
          else setLeadReport({ total: 0, statuses: [] })
        }
      }
    } catch (e: any) {
      setError(e.message)
    }
  }

  useEffect(() => {
    if (token && user) load()
  }, [selected, tab, token, user, filterFromDate, filterToDate, leadCampaignIds, leadStatus])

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

  async function duplicateCampaign(payload: { limit: number; country: string; state: string; city: string }) {
    if (!duplicateSource) return
    const response = await fetch(`${API}/campaigns/${duplicateSource.id}/duplicate`, {
      method: 'POST',
      headers: authHeaders(token),
      body: JSON.stringify(payload),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not duplicate campaign')
    setDuplicateSource(null)
    setSelected(data.id)
    await load()
  }
  function selectCampaign(id: string) {
    setSelected(id)
    setTab('campaigns')
  }

  function showAllCampaigns() {
    if (!selected && campaigns.length) setSelected(campaigns[0].id)
    setTab('campaigns')
  }

  function leadFilterQuery() {
    const params = new URLSearchParams()
    if (leadCampaignIds.length) params.set('campaign_ids', leadCampaignIds.join(','))
    if (leadStatus) params.set('status', leadStatus)
    if (filterFromDate) params.set('from_date', filterFromDate)
    if (filterToDate) params.set('to_date', filterToDate)
    return params.toString() ? `?${params}` : ''
  }

  async function exportExcel(campaignId?: string) {
    try {
      const endpoint = campaignId
        ? `${API}/campaigns/${campaignId}/leads/export.xlsx`
        : `${API}/leads/export.xlsx${leadFilterQuery()}`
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
          <h1>{{ login: 'Sign in', register: 'Create account', forgot: 'Forgot password', reset: 'Reset password' }[authMode]}</h1>
          <p className="authSub">{
            authMode === 'forgot' ? 'Enter your account email and we will send you a 6-digit code.'
              : authMode === 'reset' ? 'Enter the code from your email and choose a new password.'
                : authMode === 'login' && authForm.role === 'admin'
                  ? 'Sign in with the admin credentials from backend/.env.'
                  : 'Access your own campaigns, leads, and Excel exports.'
          }</p>
          {authMode === 'login' && (
            <label>Role
              <select value={authForm.role} onChange={e => setAuthForm({ ...authForm, role: e.target.value as 'user' | 'admin' })}>
                <option value="user">User</option>
                <option value="admin">Admin</option>
              </select>
            </label>
          )}
          {authMode === 'register' && (
            <label>Full name
              <input required minLength={2} value={authForm.name} onChange={e => setAuthForm({ ...authForm, name: e.target.value })} placeholder="Your name" />
            </label>
          )}
          <label>Email
            <input required type="email" readOnly={authMode === 'reset'} value={authForm.email} onChange={e => setAuthForm({ ...authForm, email: e.target.value })} placeholder="you@company.com" />
          </label>
          {authMode === 'reset' && (
            <label>Verification code
              <input required inputMode="numeric" autoComplete="one-time-code" pattern="\d{6}" maxLength={6} value={authForm.otp} onChange={e => setAuthForm({ ...authForm, otp: e.target.value.replace(/\D/g, '') })} placeholder="6-digit code" />
            </label>
          )}
          {authMode !== 'forgot' && (
            <label>{authMode === 'reset' ? 'New password' : 'Password'}
              <input required minLength={6} type="password" autoComplete={authMode === 'login' ? 'current-password' : 'new-password'} value={authForm.password} onChange={e => setAuthForm({ ...authForm, password: e.target.value })} placeholder="At least 6 characters" />
            </label>
          )}
          {authMode === 'reset' && (
            <label>Confirm new password
              <input required minLength={6} type="password" autoComplete="new-password" value={authForm.confirm} onChange={e => setAuthForm({ ...authForm, confirm: e.target.value })} placeholder="Repeat new password" />
            </label>
          )}
          {authMode === 'login' && authForm.role === 'user' && (
            <button type="button" className="linkBtn forgotLink" onClick={() => switchAuthMode('forgot')}>Forgot password?</button>
          )}
          {authInfo && <div className="success">{authInfo}</div>}
          {authError && <div className="error">{authError}</div>}
          <button className="primary full" disabled={authLoading}>
            {authLoading ? <LoaderCircle className="spin" size={17} /> : null}
            {authLoading ? 'Please wait…' : { login: 'Sign in', register: 'Register', forgot: 'Send code', reset: 'Reset password' }[authMode]}
          </button>
          {authMode === 'reset' && (
            <button type="button" className="linkBtn" disabled={authLoading} onClick={requestResetCode}>Didn't get a code? Resend</button>
          )}
          {authMode === 'login' && authForm.role === 'user' ? (
            <button type="button" className="linkBtn" onClick={() => switchAuthMode('register')}>Need an account? Register</button>
          ) : authMode === 'register' ? (
            <button type="button" className="linkBtn" onClick={() => switchAuthMode('login')}>Already registered? Sign in</button>
          ) : authMode !== 'login' ? (
            <button type="button" className="linkBtn" onClick={() => switchAuthMode('login')}>Back to sign in</button>
          ) : null}
        </form>
      </div>
    )
  }

  const selectedCampaign = campaigns.find(c => c.id === selected)
  const isAdmin = userIsAdmin(user)
  const visibleCampaignLeads = filterLeadsByNameAndStatus(leads, campLeadSearch, campLeadStatus)
  return <div className="shell">
    <aside className="sidebar"><div className="brand"><div className="brandIcon"><Activity size={20} /></div><div><b>LeadPilot</b><small>LEAD INTELLIGENCE</small></div></div>
      {isAdmin ? <>
        <div className="navLabel">ADMINISTRATION</div>
        <button className={`nav ${tab === 'admin' ? 'active' : ''}`} onClick={() => setTab('admin')}><ShieldCheck size={17} /> Admin dashboard</button>
      </> : <>
        <div className="navLabel">WEBSITE LEADS</div>
        <button className={`nav ${tab === 'dashboard' ? 'active' : ''}`} onClick={() => setTab('dashboard')}><LayoutDashboard size={17} /> Website Dashboard</button>
        <button className={`nav ${tab === 'campaigns' ? 'active' : ''}`} onClick={showAllCampaigns}><Building2 size={17} /> Website Campaigns</button>
        <button className={`nav ${tab === 'leads' ? 'active' : ''}`} onClick={() => setTab('leads')}><Users size={17} /> Website Leads</button>
        <button className={`nav ${tab === 'report' ? 'active' : ''}`} onClick={() => setTab('report')}><PieChartIcon size={17} /> Website Report</button>
        <div className="navLabel navLabelSpaced">LINKEDIN LEADS</div>
        <button className={`nav ${tab === 'linkedin-dashboard' ? 'active' : ''}`} onClick={() => setTab('linkedin-dashboard')}><LayoutDashboard size={17} /> LinkedIn Dashboard</button>
        <button className={`nav ${tab === 'linkedin-campaigns' || tab === 'linkedin-campaign' ? 'active' : ''}`} onClick={() => setTab('linkedin-campaigns')}><MessageSquare size={17} /> LinkedIn Campaigns</button>
        <button className={`nav ${tab === 'linkedin-leads' ? 'active' : ''}`} onClick={() => setTab('linkedin-leads')}><Users size={17} /> LinkedIn Leads</button>
      </>}
      <div className="sidebarBottom">
        <div className="safe"><ShieldCheck size={17} /><div><b>{user.name}{isAdmin ? ' · Admin' : ''}</b><small>{user.email}</small></div></div>
        <button type="button" className="nav logoutNav" onClick={logout}><LogOut size={17} /> Sign out</button>
        <small className="muted">LeadPilot · {Math.round((config.lead_submit_timeout_seconds || 300) / 60)} min / lead</small>
      </div>
    </aside>
    <main className="main">
      <header className="topbar"><div><span className="eyebrow">{isAdmin ? 'ADMINISTRATION' : isLinkedInTab(tab) ? 'LINKEDIN LEADS' : 'WEBSITE LEADS'}</span><h1>{pageTitle(tab, isAdmin)}</h1></div><div className="topActions"><span className={`statusDot ${health?.mongodb === 'connected' ? 'ok' : 'bad'}`}></span><span className="connection">{health?.mongodb === 'connected' ? 'MongoDB connected' : 'MongoDB unavailable'}</span><button className="iconBtn" onClick={load} title="Refresh"><RefreshCw size={17} /></button>{!isAdmin && !isLinkedInTab(tab) && <button className="primary" onClick={() => setShowForm(true)}><Plus size={17} /> New campaign</button>}{!isAdmin && isLinkedInTab(tab) && <button className="primary" onClick={() => setShowLinkedInForm(true)}><Plus size={17} /> New LinkedIn campaign</button>}</div></header>
      {error && <div className="error">{error}</div>}
      {isAdmin ? <AdminDashboard token={token} onUnauthorized={logout} /> : isLinkedInTab(tab) ? <LinkedInWorkspace token={token} tab={tab} showForm={showLinkedInForm} onShowForm={setShowLinkedInForm} onTab={next => setTab(next)} onError={setError} /> : <>
      {tab !== 'campaigns' && tab !== 'leads' && <section className="stats"><div className="stat"><span>Campaigns</span><strong>{campaigns.length}</strong><small><LayoutDashboard size={14} /> Your campaigns</small></div><div className="stat"><span>Leads saved</span><strong>{allLeads}</strong><small><Users size={14} /> Across campaigns</small></div><div className="stat"><span>Active campaigns</span><strong>{campaigns.filter(c => ['running', 'queued', 'processing_submissions'].includes(c.status)).length}</strong><small><Activity size={14} /> Processing now</small></div><div className="stat"><span>Provider status</span><strong className="providerValue">{health?.providers?.apify ? 'Apify' : 'Not configured'}</strong><small><Globe2 size={14} /> API credentials</small></div></section>}
      {tab === 'dashboard' ? <section className="panel campaignListPanel">
        <div className="panelHead"><div><h2>Campaigns</h2><p>Only campaigns you created appear here.</p></div><button className="secondary" onClick={load}><RefreshCw size={15} /> Refresh</button></div>
        {campaigns.length === 0 ? <div className="empty"><div className="emptyIcon"><Search size={24} /></div><h3>No campaigns yet</h3><p>Create your first campaign with category, location, and AI prompt.</p><button className="primary" onClick={() => setShowForm(true)}><Plus size={16} /> Create campaign</button></div> : <div className="campaignItems">{campaigns.map(c => <div key={c.id} className="campaignItem">
          <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
          <small>{campaignCategoryLabel(c)} · {campaignLocationLabel(c)}</small>
          <div className="campaignItemBottom dashboardActions">
            <span>{c.saved || 0} leads</span>
            <div className="campaignActions">
              <button type="button" className="secondary" onClick={() => setPromptCampaign(c)}><FileText size={14} /> View prompt</button>
              <button type="button" className="secondary" onClick={() => setDuplicateSource(c)}><Copy size={14} /> Duplicate</button>
              <button type="button" className="secondary" onClick={() => selectCampaign(c.id)}>View leads →</button>
            </div>
          </div>
          {c.error && <small className="errorText">{c.error}</small>}
        </div>)}</div>}
      </section> : tab === 'campaigns' ? <div className="campaignWorkspace">
        <section className="panel campaignListPanel">
          <div className="panelHead"><div><h2>All campaigns</h2><p>Select a campaign to view its leads.</p></div><button className="secondary" onClick={load}><RefreshCw size={15} /> Refresh</button></div>
          {campaigns.length === 0 ? <div className="empty"><h3>No campaigns yet</h3><p>Create a campaign first.</p></div> : <div className="campaignItems">{campaigns.map(c => <button type="button" key={c.id} onClick={() => setSelected(c.id)} className={`campaignItem ${selected === c.id ? 'selected' : ''}`}>
            <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
            <small>{campaignCategoryLabel(c)} · {campaignLocationLabel(c)}</small>
            <span className="campaignItemBottom"><span>{c.saved || 0} leads</span><span>View leads →</span></span>
            {c.error && <small className="errorText">{c.error}</small>}
          </button>)}</div>}
        </section>
        <section className="panel campaignLeadsPanel">
          <div className="panelHead"><div><h2>{selectedCampaign ? `${selectedCampaign.name} · Leads` : 'Campaign leads'}</h2><p>{selectedCampaign ? `${campaignCategoryLabel(selectedCampaign)} in ${campaignLocationLabel(selectedCampaign)} · ${leads.length} leads` : 'Choose a campaign from the left to view its leads.'}</p></div>{selectedCampaign && <div className="campaignActions">
            <button className="secondary" onClick={() => setPromptCampaign(selectedCampaign)}><FileText size={15} /> View prompt</button>
            <button className="secondary" onClick={() => setDuplicateSource(selectedCampaign)}><Copy size={15} /> Duplicate</button>
            <button className="secondary" onClick={() => exportExcel(selectedCampaign.id)}><Download size={15} /> Export Excel</button>
          </div>}</div>
          {selectedCampaign && <CampaignLeadFilters
            search={campLeadSearch}
            status={campLeadStatus}
            shown={visibleCampaignLeads.length}
            total={leads.length}
            onSearch={setCampLeadSearch}
            onStatus={setCampLeadStatus}
          />}
          {selectedCampaign
            ? (leads.length && !visibleCampaignLeads.length
              ? <div className="empty compact"><Search size={24} /><h3>No matching leads</h3><p>Try a different business name or submission status.</p></div>
              : <LeadTable leads={visibleCampaignLeads} />)
            : <div className="empty compact"><Building2 size={24} /><h3>No campaign selected</h3><p>Choose a campaign from the left.</p></div>}
        </section>
      </div> : tab === 'leads' ? <section className="panel campaignLeadsPanel">
        <div className="panelHead"><div><h2>All leads</h2><p>{allUserLeads.length} lead{allUserLeads.length === 1 ? '' : 's'} across your campaigns</p></div>
          <AllLeadsFilters
            campaigns={campaigns}
            campaignIds={leadCampaignIds}
            status={leadStatus}
            fromDate={filterFromDate}
            toDate={filterToDate}
            onCampaignIds={setLeadCampaignIds}
            onStatus={setLeadStatus}
            onFromDate={setFilterFromDate}
            onToDate={setFilterToDate}
          >
            <button type="button" className="secondary" onClick={() => exportExcel()}><Download size={14} /> Export</button>
          </AllLeadsFilters>
        </div>
        {allUserLeads.length === 0 && (leadCampaignIds.length || leadStatus || filterFromDate || filterToDate)
          ? <div className="empty compact"><Search size={24} /><h3>No matching leads</h3><p>No leads match the selected filters.</p></div>
          : <LeadTable leads={allUserLeads} showCampaignMeta />}
      </section> : <section className="panel reportPanel">
        <div className="panelHead"><div><h2>Submission report</h2><p>Lead outcomes across your campaigns</p></div>
          <AllLeadsFilters
            campaigns={campaigns}
            campaignIds={leadCampaignIds}
            fromDate={filterFromDate}
            toDate={filterToDate}
            onCampaignIds={setLeadCampaignIds}
            onFromDate={setFilterFromDate}
            onToDate={setFilterToDate}
          />
        </div>
        <ReportChart report={leadReport} />
      </section>}
      </>}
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
      <label>Maximum leads<select required value={form.limit} onChange={e => setForm({ ...form, limit: Number(e.target.value) })}><LeadLimitOptions /></select></label>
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
    {promptCampaign && <PromptModal campaign={promptCampaign} onClose={() => setPromptCampaign(null)} />}
    {duplicateSource && <DuplicateModal campaign={duplicateSource} onClose={() => setDuplicateSource(null)} onSubmit={duplicateCampaign} />}
  </div>
}

type DuplicatePayload = { limit: number; country: string; state: string; city: string }

function DuplicateModal({ campaign, onClose, onSubmit }: {
  campaign: Campaign
  onClose: () => void
  onSubmit: (payload: DuplicatePayload) => Promise<void>
}) {
  const [limit, setLimit] = useState(campaign.limit || 25)
  const [countryName, setCountryName] = useState(campaign.country || '')
  const [stateName, setStateName] = useState(campaign.state || '')
  const [city, setCity] = useState(campaign.city || '')
  const [countries, setCountries] = useState<ICountry[]>([])
  const [states, setStates] = useState<IState[]>([])
  const [cities, setCities] = useState<ICity[]>([])
  const [locationLoading, setLocationLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const countryCode = countries.find(c => c.name === countryName)?.iso2 || ''
  const stateCode = states.find(s => s.name === stateName)?.iso2 || ''

  useEffect(() => {
    let cancelled = false
    ; (async () => {
      try {
        setLocationLoading(true)
        const list = [...await getCountries()].sort((a, b) => a.name.localeCompare(b.name))
        if (cancelled) return
        setCountries(list)
        if (!list.some(c => c.name === countryName)) {
          setCountryName((list.find(c => c.iso2 === DEFAULT_COUNTRY_CODE) || list[0])?.name || '')
        }
      } catch (err: any) {
        if (!cancelled) setError(err?.message || 'Could not load countries')
      } finally {
        if (!cancelled) setLocationLoading(false)
      }
    })()
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (!countryCode) return
    let cancelled = false
    ; (async () => {
      try {
        setLocationLoading(true)
        const list = [...await getStatesOfCountry(countryCode)].sort((a, b) => a.name.localeCompare(b.name))
        if (cancelled) return
        setStates(list)
        if (!list.some(s => s.name === stateName)) setStateName(list[0]?.name || '')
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
  }, [countryCode])

  useEffect(() => {
    if (!countryCode || !stateCode) {
      setCities([])
      return
    }
    let cancelled = false
    ; (async () => {
      try {
        setLocationLoading(true)
        const list = [...await getCitiesOfState(countryCode, stateCode)].sort((a, b) => a.name.localeCompare(b.name))
        if (cancelled) return
        setCities(list)
        if (!list.some(c => c.name === city)) setCity(list[0]?.name || '')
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
  }, [countryCode, stateCode])

  function onCountryChange(code: string) {
    setCountryName(countries.find(c => c.iso2 === code)?.name || '')
    setStateName('')
    setCity('')
    setStates([])
    setCities([])
  }

  function onStateChange(code: string) {
    setStateName(states.find(s => s.iso2 === code)?.name || '')
    setCity('')
    setCities([])
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await onSubmit({ limit, country: countryName, state: stateName, city })
    } catch (err: any) {
      setError(err.message || 'Could not duplicate campaign')
    } finally {
      setSubmitting(false)
    }
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}><form className="modal" onSubmit={submit}>
    <div className="modalHead"><div><span className="eyebrow">DUPLICATE CAMPAIGN</span><h2>{campaign.name}</h2></div><button type="button" className="close" onClick={onClose}>×</button></div>
    <p className="sub">A new campaign will start with the same category, search, AI prompt, and sender details. Choose the location and number of leads below.</p>
    <div className="adminCampaignMeta">
      <span><b>Category:</b> {campaignCategoryLabel(campaign)}</span>
      <span><b>Search:</b> {campaign.query}</span>
      <span><b>Original:</b> {campaignLocationLabel(campaign)} · {campaign.limit} leads</span>
    </div>
    <div className="three">
      <label>Country
        <select required value={countryCode} onChange={e => onCountryChange(e.target.value)} disabled={!countries.length}>
          {!countries.length && <option value="">Loading countries…</option>}
          {countries.map(country => <option key={country.iso2} value={country.iso2}>{country.name}</option>)}
        </select>
      </label>
      <label>State
        <select required value={stateCode} onChange={e => onStateChange(e.target.value)} disabled={!countryCode || !states.length}>
          {!states.length && <option value="">{locationLoading ? 'Loading states…' : 'No states found'}</option>}
          {states.map(st => <option key={st.iso2} value={st.iso2}>{st.name}</option>)}
        </select>
      </label>
      <label>City
        <select required value={city} onChange={e => setCity(e.target.value)} disabled={!stateCode || !cities.length}>
          {!cities.length && <option value="">{locationLoading ? 'Loading cities…' : 'No cities found'}</option>}
          {cities.map(c => <option key={`${c.id}-${c.name}`} value={c.name}>{c.name}</option>)}
        </select>
      </label>
    </div>
    <label>Maximum leads<select required value={limit} onChange={e => setLimit(Number(e.target.value))}><LeadLimitOptions /></select></label>
    {error && <div className="error">{error}</div>}
    <button className="primary full" disabled={submitting || !countryName || !stateName || !city}>{submitting ? <LoaderCircle className="spin" size={17} /> : <Copy size={17} />} {submitting ? 'Starting campaign' : 'Duplicate and start'}</button>
  </form></div>
}

function PromptModal({ campaign, onClose }: { campaign: Campaign; onClose: () => void }) {
  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}><div className="modal promptModal">
    <div className="modalHead"><div><span className="eyebrow">CAMPAIGN AI PROMPT</span><h2>{campaign.name}</h2></div><button type="button" className="close" onClick={onClose}>×</button></div>
    <pre className="promptText">{campaign.ai_prompt || 'No AI prompt saved for this campaign.'}</pre>
    {campaign.ai_prompt && <button type="button" className="secondary" onClick={() => navigator.clipboard?.writeText(campaign.ai_prompt || '')}><Copy size={15} /> Copy prompt</button>}
  </div></div>
}

function formatDate(value?: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}

function AdminDashboard({ token, onUnauthorized }: { token: string; onUnauthorized: () => void }) {
  const [view, setView] = useState<'campaigns' | 'users'>('campaigns')
  const [stats, setStats] = useState<AdminStats | null>(null)
  const [adminUsers, setAdminUsers] = useState<AdminUser[]>([])
  const [adminCampaigns, setAdminCampaigns] = useState<AdminCampaign[]>([])
  const [userFilter, setUserFilter] = useState('')
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const [campaignLeads, setCampaignLeads] = useState<Lead[]>([])
  const [loading, setLoading] = useState(false)
  const [adminError, setAdminError] = useState('')
  const [promptOpen, setPromptOpen] = useState(false)

  async function adminGet(path: string) {
    const response = await fetch(`${API}/admin${path}`, { headers: authHeaders(token, false) })
    if (response.status === 401) {
      onUnauthorized()
      throw new Error('Session expired')
    }
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      if (response.status === 404) {
        throw new Error('Admin API routes are missing on this server. Deploy the latest backend/app/main.py and restart.')
      }
      throw new Error(typeof data.detail === 'string' ? data.detail : 'Admin request failed')
    }
    return data
  }

  async function loadOverview() {
    try {
      const [s, u] = await Promise.all([adminGet('/stats'), adminGet('/users')])
      setStats(s)
      setAdminUsers(u)
    } catch (e: any) {
      setAdminError(e.message)
    }
  }

  async function loadCampaigns() {
    setLoading(true)
    try {
      const params = new URLSearchParams()
      if (userFilter) params.set('user_id', userFilter)
      if (search.trim()) params.set('q', search.trim())
      const list: AdminCampaign[] = await adminGet(`/campaigns?${params}`)
      setAdminCampaigns(list)
      if (selectedId && !list.some(c => c.id === selectedId)) setSelectedId('')
      setAdminError('')
    } catch (e: any) {
      setAdminError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { loadOverview() }, [])
  useEffect(() => {
    const timer = setTimeout(loadCampaigns, 250)
    return () => clearTimeout(timer)
  }, [userFilter, search])

  useEffect(() => {
    if (!selectedId) {
      setCampaignLeads([])
      return
    }
    let cancelled = false
      ; (async () => {
        try {
          const list = await adminGet(`/campaigns/${selectedId}/leads`)
          if (!cancelled) setCampaignLeads(list)
        } catch (e: any) {
          if (!cancelled) setAdminError(e.message)
        }
      })()
    return () => { cancelled = true }
  }, [selectedId])

  async function download(path: string, filename: string) {
    try {
      const response = await fetch(`${API}/admin${path}`, { headers: authHeaders(token, false) })
      if (!response.ok) throw new Error('Could not export Excel file')
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (e: any) {
      setAdminError(e.message || 'Excel export failed')
    }
  }

  function refresh() {
    loadOverview()
    loadCampaigns()
  }

  function showUserCampaigns(userId: string) {
    setUserFilter(userId)
    setSelectedId('')
    setView('campaigns')
  }

  const selectedCampaign = adminCampaigns.find(c => c.id === selectedId)
  const filteredUser = adminUsers.find(u => u.id === userFilter)

  return <>
    {adminError && <div className="error">{adminError}</div>}
    <section className="stats">
      <div className="stat"><span>Users</span><strong>{stats?.users ?? '—'}</strong><small><Users size={14} /> Registered accounts</small></div>
      <div className="stat"><span>Campaigns</span><strong>{stats?.campaigns ?? '—'}</strong><small><LayoutDashboard size={14} /> All users</small></div>
      <div className="stat"><span>Active campaigns</span><strong>{stats?.active_campaigns ?? '—'}</strong><small><Activity size={14} /> Processing now</small></div>
      <div className="stat"><span>Leads saved</span><strong>{stats?.leads_saved ?? '—'}</strong><small><Building2 size={14} /> Across all users</small></div>
    </section>
    <div className="adminTabs">
      <button type="button" className={`secondary ${view === 'campaigns' ? 'activeTab' : ''}`} onClick={() => setView('campaigns')}><LayoutDashboard size={15} /> All campaigns</button>
      <button type="button" className={`secondary ${view === 'users' ? 'activeTab' : ''}`} onClick={() => setView('users')}><Users size={15} /> Users</button>
      <button type="button" className="secondary" onClick={refresh}><RefreshCw size={15} /> Refresh</button>
    </div>
    {view === 'users' ? <section className="panel">
      <div className="panelHead"><div><h2>Users</h2><p>{adminUsers.length} registered accounts.</p></div></div>
      <div className="tableWrap">
        <table>
          <thead><tr><th>NAME</th><th>EMAIL</th><th>ROLE</th><th>CAMPAIGNS</th><th>LEADS SAVED</th><th>JOINED</th><th>LAST CAMPAIGN</th><th></th></tr></thead>
          <tbody>
            {adminUsers.map(u => <tr key={u.id}>
              <td><b>{u.name}</b></td>
              <td>{u.email}</td>
              <td><span className={`pill ${u.is_admin ? 'completed' : 'queued'}`}>{u.is_admin ? 'admin' : 'user'}</span></td>
              <td>{u.campaigns}</td>
              <td>{u.leads_saved}</td>
              <td>{formatDate(u.created_at)}</td>
              <td>{formatDate(u.last_campaign_at)}</td>
              <td><button type="button" className="secondary" disabled={!u.campaigns} onClick={() => showUserCampaigns(u.id)}>View campaigns →</button></td>
            </tr>)}
          </tbody>
        </table>
      </div>
    </section> : <div className="campaignWorkspace">
      <section className="panel campaignListPanel">
        <div className="panelHead"><div><h2>All campaigns</h2><p>{filteredUser ? `Campaigns by ${filteredUser.name}` : 'Campaigns from every user.'} · {adminCampaigns.length} shown</p></div>
          <button className="secondary" onClick={() => download(`/leads/export.xlsx${userFilter ? `?user_id=${encodeURIComponent(userFilter)}` : ''}`, 'leadpilot-admin-leads.xlsx')}><Download size={15} /> Export</button>
        </div>
        <div className="adminFilters">
          <select value={userFilter} onChange={e => { setUserFilter(e.target.value); setSelectedId('') }}>
            <option value="">All users</option>
            {adminUsers.map(u => <option key={u.id} value={u.id}>{u.name} ({u.email})</option>)}
          </select>
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search name, category, city…" />
        </div>
        {loading && !adminCampaigns.length ? <div className="empty compact"><LoaderCircle className="spin" size={22} /></div>
          : adminCampaigns.length === 0 ? <div className="empty compact"><h3>No campaigns found</h3><p>Try a different user or search.</p></div>
            : <div className="campaignItems">{adminCampaigns.map(c => <button type="button" key={c.id} onClick={() => setSelectedId(c.id)} className={`campaignItem ${selectedId === c.id ? 'selected' : ''}`}>
              <span className="campaignItemTop"><b>{c.name}</b><span className={`pill ${c.status}`}>{c.status}</span></span>
              <small>{campaignCategoryLabel(c)} · {campaignLocationLabel(c)}</small>
              <small className="sub">Owner: {c.owner_name || 'Unknown'}{c.owner_email ? ` · ${c.owner_email}` : ''} · {formatDate(c.created_at)}</small>
              <span className="campaignItemBottom"><span>{c.saved || 0} leads</span><span>View leads →</span></span>
              {c.error && <small className="errorText">{c.error}</small>}
            </button>)}</div>}
      </section>
      <section className="panel campaignLeadsPanel">
        <div className="panelHead"><div><h2>{selectedCampaign ? `${selectedCampaign.name} · Leads` : 'Campaign leads'}</h2><p>{selectedCampaign ? `${selectedCampaign.owner_name || 'Unknown owner'} · ${campaignCategoryLabel(selectedCampaign)} in ${campaignLocationLabel(selectedCampaign)} · ${campaignLeads.length} leads` : 'Choose a campaign from the left to view its leads.'}</p></div>
          {selectedCampaign && <div className="campaignActions">
            <button className="secondary" onClick={() => setPromptOpen(true)}><FileText size={15} /> View prompt</button>
            <button className="secondary" onClick={() => download(`/campaigns/${selectedCampaign.id}/leads/export.xlsx`, 'campaign-leads.xlsx')}><Download size={15} /> Export Excel</button>
          </div>}
        </div>
        {selectedCampaign ? <>
          <div className="adminCampaignMeta">
            <span><b>Sender:</b> {selectedCampaign.sender_name || '—'} · {selectedCampaign.sender_email || '—'}</span>
            <span><b>Company:</b> {selectedCampaign.sender_company || '—'}</span>
            <span><b>Search:</b> {selectedCampaign.query}</span>
            <span><b>Limit:</b> {selectedCampaign.limit} · <b>Processed:</b> {selectedCampaign.processed || 0}</span>
          </div>
          <LeadTable leads={campaignLeads} />
        </> : <div className="empty compact"><Building2 size={24} /><h3>No campaign selected</h3><p>Choose a campaign from the left.</p></div>}
      </section>
    </div>}
    {promptOpen && selectedCampaign && <PromptModal campaign={selectedCampaign} onClose={() => setPromptOpen(false)} />}
  </>
}

// "Timed out" and "Already submitted" are no longer shown as statuses; older leads that
// still carry them are displayed (and filtered/reported) as Failed and Skipped.
const STATUS_ALIASES: Record<string, string> = { timeout: 'failed', already_submitted: 'skipped' }

function normalizeSubmissionStatus(status?: string) {
  const value = status || 'not_requested'
  return STATUS_ALIASES[value] || value
}

function submissionStatusLabel(status?: string) {
  status = normalizeSubmissionStatus(status)
  if (status === 'confirmed') return 'Confirmed'
  if (status === 'attempted') return 'Attempted'
  if (status === 'needs_review') return 'Needs review'
  if (status === 'skipped') return 'Skipped'
  if (status === 'failed') return 'Failed'
  if (status === 'no_form') return 'No form'
  if (status === 'no_website') return 'No website'
  if (status === 'submitted') return 'Submitted'
  return (status || 'not requested').split('_').join(' ')
}

function campaignLeadLocation(lead: Lead) {
  return [lead.campaign_city, lead.campaign_state, lead.campaign_country].filter(Boolean).join(', ') || '—'
}

function campaignLeadCategory(lead: Lead) {
  if (lead.campaign_subcategory && lead.campaign_category) return `${lead.campaign_category} › ${lead.campaign_subcategory}`
  return lead.campaign_subcategory || lead.campaign_category || '—'
}

const SUBMISSION_STATUS_OPTIONS = [
  { value: 'confirmed', label: 'Confirmed' },
  { value: 'attempted', label: 'Attempted' },
  { value: 'failed', label: 'Failed' },
  { value: 'skipped', label: 'Skipped' },
  { value: 'needs_review', label: 'Needs review' },
  { value: 'no_form', label: 'No form' },
  { value: 'no_website', label: 'No website' },
  { value: 'not_requested', label: 'Not requested' },
]

function filterLeadsByNameAndStatus(leads: Lead[], search: string, status: string) {
  const needle = search.trim().toLowerCase()
  return leads.filter(l => {
    if (needle && !(l.name || '').toLowerCase().includes(needle)) return false
    if (status) {
      if (normalizeSubmissionStatus(l.form_submit_status) !== status) return false
    }
    return true
  })
}

function StatusSelect({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return <label className="inlineField">Status
    <select value={value} onChange={e => onChange(e.target.value)} aria-label="Submission status">
      <option value="">All</option>
      {SUBMISSION_STATUS_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  </label>
}

// Dropdown with a checkbox per option (multi-select).
function CheckboxMultiSelect({ options, selected, onChange, placeholder }: {
  options: { value: string; label: string }[]
  selected: string[]
  onChange: (values: string[]) => void
  placeholder: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  const summary = selected.length === 0
    ? placeholder
    : selected.length === 1
      ? options.find(o => o.value === selected[0])?.label || '1 selected'
      : `${selected.length} campaigns selected`

  function toggle(value: string) {
    onChange(selected.includes(value) ? selected.filter(v => v !== value) : [...selected, value])
  }

  return <div className="multiSelect" ref={ref}>
    <button type="button" className="multiBtn" onClick={() => setOpen(o => !o)} aria-expanded={open}>
      <span>{summary}</span><ChevronDown size={14} />
    </button>
    {open && <div className="multiMenu">
      {options.length === 0 && <small className="sub">No campaigns yet</small>}
      {options.length > 0 && <label className="multiOption multiAll">
        <input type="checkbox" checked={selected.length === 0} onChange={() => onChange([])} />
        <span>All campaigns</span>
      </label>}
      {options.map(o => <label key={o.value} className="multiOption">
        <input type="checkbox" checked={selected.includes(o.value)} onChange={() => toggle(o.value)} />
        <span>{o.label}</span>
      </label>)}
    </div>}
  </div>
}

// Compact toolbar meant to sit on the same row as a panel heading. `children` render at the end (e.g. Export).
function AllLeadsFilters({ campaigns, campaignIds, status, fromDate, toDate, onCampaignIds, onStatus, onFromDate, onToDate, children }: {
  campaigns: Campaign[]
  campaignIds: string[]
  // Omit status/onStatus to hide the submission status filter (used on the Report page).
  status?: string
  fromDate: string
  toDate: string
  onCampaignIds: (value: string[]) => void
  onStatus?: (value: string) => void
  onFromDate: (value: string) => void
  onToDate: (value: string) => void
  children?: React.ReactNode
}) {
  const active = campaignIds.length > 0 || (!!onStatus && !!status) || !!fromDate || !!toDate
  return <div className="filterBar">
    <label className="inlineField">From<input type="date" value={fromDate} onChange={e => onFromDate(e.target.value)} /></label>
    <label className="inlineField">To<input type="date" value={toDate} onChange={e => onToDate(e.target.value)} /></label>
    <CheckboxMultiSelect
      options={campaigns.map(c => ({ value: c.id, label: c.name }))}
      selected={campaignIds}
      onChange={onCampaignIds}
      placeholder="All campaigns"
    />
    {onStatus && <StatusSelect value={status || ''} onChange={onStatus} />}
    <button type="button" className="secondary clearBtn" disabled={!active} title="Clear filters" onClick={() => { onCampaignIds([]); onStatus?.(''); onFromDate(''); onToDate('') }}>Clear</button>
    {children}
  </div>
}

function CampaignLeadFilters({ search, status, shown, total, onSearch, onStatus }: {
  search: string
  status: string
  shown: number
  total: number
  onSearch: (value: string) => void
  onStatus: (value: string) => void
}) {
  const active = !!search || !!status
  return <div className="filterRow">
    <label className="inlineField searchField"><Search size={14} />
      <input type="search" value={search} onChange={e => onSearch(e.target.value)} placeholder="Search business name" aria-label="Business name" />
    </label>
    <StatusSelect value={status} onChange={onStatus} />
    <button type="button" className="secondary clearBtn" disabled={!active} title="Clear filters" onClick={() => { onSearch(''); onStatus('') }}>Clear</button>
    <small className="filterCount">{shown} of {total}</small>
  </div>
}

const REPORT_COLORS: Record<string, string> = {
  confirmed: '#16845c',
  attempted: '#3269a8',
  failed: '#c15f47',
  skipped: '#c4922a',
  needs_review: '#6c7c87',
  no_form: '#93a29b',
  no_website: '#b0b8b4',
  not_requested: '#c5cdc8',
}

function reportColor(status: string, index: number) {
  return REPORT_COLORS[status] || ['#7c6bb0', '#3d8b8b', '#b06b7c', '#6b8fb0'][index % 4]
}

function ReportChart({ report }: { report: LeadReport }) {
  const [activeLabel, setActiveLabel] = useState<string | null>(null)
  const slices = report.statuses.filter(item => item.count > 0)
  if (!report.total || !slices.length) {
    return <div className="empty compact"><PieChartIcon size={24} /><h3>No report data</h3><p>Leads matching these filters will appear in the chart.</p></div>
  }
  return <div className="reportLayout">
    <PieChart
      slices={slices.map((item, index) => ({ label: item.label, value: item.count, color: reportColor(item.status, index) }))}
      total={report.total}
      activeLabel={activeLabel}
      onActive={setActiveLabel}
    />
    <div className="reportLegend">
      <div className="reportTotal"><span>Total leads</span><strong>{report.total}</strong></div>
      {slices.map((item, index) => <div
        key={item.status}
        className={`legendRow ${activeLabel === item.label ? 'active' : ''} ${activeLabel && activeLabel !== item.label ? 'dim' : ''}`}
        onMouseEnter={() => setActiveLabel(item.label)}
        onMouseLeave={() => setActiveLabel(null)}
      >
        <span className="legendSwatch" style={{ background: reportColor(item.status, index) }}></span>
        <span>{item.label}</span>
        <b>{item.count}</b>
        <small>{Math.round((item.count / report.total) * 100)}%</small>
      </div>)}
    </div>
  </div>
}

type PieSlice = { label: string; value: number; color: string }

function PieChart({ slices, total, activeLabel, onActive }: {
  slices: PieSlice[]
  total: number
  activeLabel: string | null
  onActive: (label: string | null) => void
}) {
  const [tip, setTip] = useState<{ x: number; y: number } | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const cx = 130
  const cy = 130
  const r = 104
  let angle = -Math.PI / 2
  const active = slices.find(s => s.label === activeLabel)

  function move(e: React.MouseEvent) {
    const rect = wrapRef.current?.getBoundingClientRect()
    if (rect) setTip({ x: e.clientX - rect.left, y: e.clientY - rect.top })
  }

  const paths = slices.map(slice => {
    const portion = slice.value / total
    const sweep = portion * Math.PI * 2
    const start = angle
    angle += sweep
    const isActive = activeLabel === slice.label
    const mid = start + sweep / 2
    const shift = isActive && slices.length > 1 ? 7 : 0
    const transform = `translate(${Math.cos(mid) * shift} ${Math.sin(mid) * shift})`
    const common = {
      className: `pieSlice ${isActive ? 'active' : ''} ${activeLabel && !isActive ? 'dim' : ''}`,
      fill: slice.color,
      transform,
      onMouseEnter: () => onActive(slice.label),
      onMouseMove: move,
      onMouseLeave: () => { onActive(null); setTip(null) },
    }
    if (portion >= 0.999) {
      return <circle key={slice.label} {...common} cx={cx} cy={cy} r={r} />
    }
    const x1 = cx + r * Math.cos(start)
    const y1 = cy + r * Math.sin(start)
    const x2 = cx + r * Math.cos(angle)
    const y2 = cy + r * Math.sin(angle)
    const large = sweep > Math.PI ? 1 : 0
    return <path key={slice.label} {...common} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2} Z`} />
  })
  return <div className="pieWrap" ref={wrapRef}>
    <svg className="pieChart" viewBox="0 0 260 260" role="img" aria-label="Lead status pie chart">{paths}</svg>
    {active && tip && <div className="pieTooltip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
      <span className="legendSwatch" style={{ background: active.color }}></span>
      <div><b>{active.label}</b><small>{active.value} lead{active.value === 1 ? '' : 's'} · {Math.round((active.value / total) * 1000) / 10}%</small></div>
    </div>}
  </div>
}

function submissionPillClass(rawStatus?: string) {
  const status = normalizeSubmissionStatus(rawStatus)
  if (['confirmed', 'submitted'].includes(status)) return 'completed'
  if (status === 'attempted') return 'queued'
  if (status.includes('fail')) return 'failed'
  return 'queued'
}

function uniqueValues(values: (string | undefined)[]) {
  return [...new Set(values.map(v => (v || '').trim()).filter(Boolean))]
}

function leadInfoLinks(lead: Lead): InfoLink[] {
  const links: InfoLink[] = []
  if (lead.website) links.push({ key: 'website', href: externalHref(lead.website), label: hostLabel(lead.website), title: lead.website, icon: <Globe2 size={13} />, external: true })
  if (lead.contact_page) links.push({ key: 'contact', href: externalHref(lead.contact_page), label: 'Contact page', title: lead.contact_page, icon: <ExternalLink size={13} />, external: true })
  const emails = uniqueValues(lead.emails || [])
  const phones = uniqueValues([lead.phone, ...(lead.phones || [])])
  const emailLink = (e: string): InfoLink => ({ key: `email-${e}`, href: `mailto:${e}`, label: e, icon: <Mail size={13} /> })
  const phoneLink = (p: string): InfoLink => ({ key: `phone-${p}`, href: `tel:${p}`, label: p, icon: <Phone size={13} /> })
  if (emails[0]) links.push(emailLink(emails[0]))
  if (phones[0]) links.push(phoneLink(phones[0]))
  links.push(...emails.slice(1).map(emailLink), ...phones.slice(1).map(phoneLink))
  return links
}

function LeadTable({ leads, showCampaignMeta = false }: { leads: Lead[]; showCampaignMeta?: boolean }) {
  if (!leads.length) return <div className="empty compact"><Building2 size={24} /><h3>No leads saved yet</h3><p>When a campaign completes, discovered businesses will appear here.</p></div>
  return <div className="tableWrap">
    <table className={`leadsTable websiteLeadsTable ${showCampaignMeta ? 'withMeta' : ''}`}>
      <thead>
        <tr>
          {showCampaignMeta && <th>DATE</th>}
          {showCampaignMeta && <th>CAMPAIGN</th>}
          <th>BUSINESS</th>
          <th>OTHER INFORMATION</th>
          <th>AI MESSAGE</th>
          <th>SUBMISSION STATUS</th>
          <th>SUBMIT PAGE MESSAGE</th>
          <th>SUBMISSION DETAIL</th>
        </tr>
      </thead>
      <tbody>
        {leads.map(l => {
          const message = l.generated_message || (l.ai_message_error ? `AI message failed: ${l.ai_message_error}` : '')
          const campaignMeta = [campaignLeadCategory(l), campaignLeadLocation(l)].filter(v => v !== '—').join('\n')
          return <tr key={l.id}>
            {showCampaignMeta && <td>{formatDate(l.created_at)}</td>}
            {showCampaignMeta && <td className="nameCell">
              <b>{l.campaign_name || '—'}</b>
              {campaignMeta && <ExpandableText content={campaignMeta} lines={4} className="metaCell" />}
            </td>}
            <td className="nameCell">
              <b>{l.name || '—'}</b>
              {l.address && <ExpandableText content={l.address} lines={4} className="metaCell" />}
            </td>
            <td><OtherInfo links={leadInfoLinks(l)} /></td>
            <td><ExpandableText content={message} lines={4} muted={!l.generated_message} /></td>
            <td><div className="statusCell">
              <span className={`pill ${submissionPillClass(l.form_submit_status)}`}>{submissionStatusLabel(l.form_submit_status)}</span>
              {l.crawl_status && <small className={l.crawl_status === 'completed' ? '' : 'failed'}>Crawl: {l.crawl_status.split('_').join(' ')}</small>}
            </div></td>
            <td><ExpandableText content={l.submit_page_message} lines={4} className="compactCell" /></td>
            <td><ExpandableText content={l.form_submit_message || l.form_qualification_detail} lines={4} className="compactCell" /></td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}

