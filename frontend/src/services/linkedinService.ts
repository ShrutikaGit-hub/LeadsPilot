const API = '/api'
const TOKEN_KEY = 'leadpilot_token'

export type LinkedInCampaign = {
  id: string
  name: string
  campaign_name?: string
  target_profile_url: string
  target_profile_name?: string
  target_profile_urls?: string[]
  schedule?: string
  schedule_enabled?: boolean
  schedule_hour?: number
  schedule_timezone?: string
  next_run_at?: string | null
  last_run_at?: string | null
  last_run_added?: number
  actor_id?: string
  actor_run_id?: string
  max_results: number
  date_range?: string
  enrich_contacts?: boolean
  status: string
  total_comments: number
  total_unique_authors: number
  enriched_count: number
  created_at: string
  updated_at?: string
  error?: string
}

export type LinkedInLead = {
  id: string
  campaign_id: string
  campaign_name?: string
  daily_campaign?: boolean
  target_profile?: { url?: string | null; name?: string | null }
  name?: string | null
  linkedin_profile?: string | null
  job_title?: string | null
  company?: string | null
  comment_text?: string | null
  post_content?: string | null
  original_post_url?: string | null
  post_date?: string | null
  comment_date?: string | null
  business_email?: string | null
  website?: string | null
  enrichment_status?: string | null
  lead?: { name?: string | null; linkedin_url?: string | null; headline?: string | null; job_title?: string | null; company?: string | null }
  comment?: { id?: string | null; text?: string | null; url?: string | null; date?: string | null; reaction_count?: number | null }
  post?: { url?: string | null; content?: string | null; date?: string | null; author_name?: string | null; author_linkedin_url?: string | null; author_headline?: string | null }
  enrichment?: {
    status?: string | null
    company_name?: string | null
    job_title?: string | null
    company_website?: string | null
    business_email?: string | null
    business_phone?: string | null
    company_linkedin_url?: string | null
  }
  created_at?: string
}

export type LinkedInStats = {
  total_campaigns: number
  total_comments: number
  total_unique_authors: number
  enriched_leads: number
  active_campaigns: number
}

export type LinkedInConfig = {
  actor_configured: boolean
  provider: string
  supports_date_range: boolean
  date_range_options: { value: string; label: string }[]
  default_max_comments: number
  max_comments: number
  all_comments_cap?: number
  supports_daily_schedule?: boolean
  max_profiles?: number
  daily_run_hour?: number
}

export type LinkedInLeadPage = {
  items: LinkedInLead[]
  total: number
  page: number
  page_size: number
}

export type LinkedInProfileOption = {
  value: string
  url: string
  name?: string
  label: string
  leads: number
}

export type LinkedInCampaignPayload = {
  name: string
  target_profile_urls: string[]
  timezone: string
  enrich_contacts: boolean
}

export function profileSlug(url?: string | null) {
  return (url || '').replace(/\/+$/, '').split('/').pop() || ''
}

export function isDaily(campaign: LinkedInCampaign) {
  return campaign.schedule === 'daily'
}

export function campaignProfileLabel(campaign: LinkedInCampaign) {
  const count = campaign.target_profile_urls?.length || 1
  if (count > 1) return `${count} profiles`
  return campaign.target_profile_name || profileSlug(campaign.target_profile_url)
}

export function formatHour(hour = 11) {
  return `${hour % 12 || 12}:00 ${hour < 12 ? 'AM' : 'PM'}`
}

export function campaignStatus(campaign: LinkedInCampaign) {
  const active = ['pending', 'queued', 'running', 'enriching'].includes(campaign.status)
  if (isDaily(campaign) && !campaign.schedule_enabled && !active) return 'paused'
  return campaign.status
}

export function scheduleLabel(campaign: LinkedInCampaign) {
  if (!isDaily(campaign)) return ''
  if (!campaign.schedule_enabled) return 'Daily schedule paused'
  const daily = `Daily at ${formatHour(campaign.schedule_hour)}`
  if (!campaign.next_run_at) return daily
  const next = new Date(campaign.next_run_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
  return `${daily} · Next ${next}`
}

export function parseProfileList(value: string) {
  const seen = new Set<string>()
  const urls: string[] = []
  const invalid: string[] = []
  for (const entry of value.split(/[\s,;]+/).map(part => part.trim()).filter(Boolean)) {
    if (validateLinkedInProfileUrl(entry)) {
      invalid.push(entry)
      continue
    }
    const url = new URL(entry.startsWith('http') ? entry : `https://${entry}`)
    const slug = profileSlug(url.pathname).toLowerCase()
    if (seen.has(slug)) continue
    seen.add(slug)
    urls.push(entry)
  }
  return { urls, invalid }
}

function authHeaders(token: string, json = true): HeadersInit {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` }
  if (json) headers['Content-Type'] = 'application/json'
  return headers
}

async function parseError(response: Response) {
  const data = await response.json().catch(() => ({}))
  const detail = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail
  throw new Error(typeof detail === 'string' ? detail : 'Request failed')
}

async function request<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: { ...authHeaders(token, !(init?.body instanceof FormData) && init?.method !== 'GET'), ...(init?.headers || {}) },
  })
  if (response.status === 401) {
    localStorage.removeItem(TOKEN_KEY)
    throw new Error('Session expired')
  }
  if (!response.ok) await parseError(response)
  return response.json()
}

export function validateLinkedInProfileUrl(value: string) {
  const text = value.trim()
  if (!text) return 'LinkedIn profile URL is required.'
  try {
    const url = new URL(text.startsWith('http') ? text : `https://${text}`)
    if (!/(^|\.)linkedin\.com$/i.test(url.hostname)) return 'Enter a LinkedIn profile URL such as https://www.linkedin.com/in/username/'
    if (!/^\/in\/[^/]+\/?$/i.test(url.pathname)) return 'Enter a LinkedIn profile URL in the form https://www.linkedin.com/in/username/'
    return ''
  } catch {
    return 'Enter a valid LinkedIn profile URL.'
  }
}

export const linkedinService = {
  config: (token: string) => request<LinkedInConfig>(token, '/linkedin/config'),
  stats: (token: string) => request<LinkedInStats>(token, '/linkedin/stats'),
  campaigns: (token: string) => request<LinkedInCampaign[]>(token, '/linkedin/campaigns'),
  campaign: (token: string, id: string) => request<LinkedInCampaign>(token, `/linkedin/campaigns/${id}`),
  createCampaign: (token: string, payload: LinkedInCampaignPayload) =>
    request<{ id: string; message: string }>(token, '/linkedin/campaigns', { method: 'POST', body: JSON.stringify(payload) }),
  startCampaign: (token: string, id: string) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}/start`, { method: 'POST' }),
  profiles: (token: string, campaignId = '') =>
    request<LinkedInProfileOption[]>(token, `/linkedin/profiles${campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : ''}`),
  addProfiles: (token: string, id: string, urls: string[]) =>
    request<{ id: string; added: number; message: string }>(token, `/linkedin/campaigns/${id}/profiles`, {
      method: 'POST',
      body: JSON.stringify({ target_profile_urls: urls }),
    }),
  setSchedule: (token: string, id: string, enabled: boolean) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}/schedule`, { method: 'POST', body: JSON.stringify({ enabled }) }),
  cancelCampaign: (token: string, id: string) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}/cancel`, { method: 'POST' }),
  results: (token: string, id: string, params: URLSearchParams) =>
    request<LinkedInLeadPage>(token, `/linkedin/campaigns/${id}/results?${params}`),
  leads: (token: string, params: URLSearchParams) =>
    request<LinkedInLeadPage>(token, `/linkedin/leads?${params}`),
  lead: (token: string, id: string) => request<LinkedInLead>(token, `/linkedin/leads/${id}`),
  async exportCampaign(token: string, id: string, filename: string) {
    const response = await fetch(`${API}/linkedin/campaigns/${id}/export`, { headers: authHeaders(token, false) })
    if (!response.ok) throw new Error('Could not export Excel file')
    downloadBlob(await response.blob(), filename)
  },
  async exportLeads(token: string, params: URLSearchParams, filename: string) {
    const query = params.toString() ? `?${params}` : ''
    const response = await fetch(`${API}/linkedin/leads/export${query}`, { headers: authHeaders(token, false) })
    if (!response.ok) throw new Error('Could not export Excel file')
    downloadBlob(await response.blob(), filename)
  },
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
