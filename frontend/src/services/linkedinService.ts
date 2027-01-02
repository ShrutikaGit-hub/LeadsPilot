import type { LeadReport } from '../components/ReportChart'

const API = '/api'
const TOKEN_KEY = 'leadpilot_token'

export type CampaignBrand = string
export type BrandOption = { id: CampaignBrand; label: string; website?: string; ai_prompt?: string; email_ai_prompt?: string }
export type NewBrandPayload = { name: string; website: string; description: string }

export const CAMPAIGN_BRANDS: BrandOption[] = [
  { id: 'socialchamps', label: 'SocialChamps' },
  { id: 'sociocreator', label: 'SocioCreator' },
]

const brandLabels = new Map(CAMPAIGN_BRANDS.map(b => [b.id, b.label]))

export function rememberBrands(brands: BrandOption[]) {
  for (const b of brands) brandLabels.set(b.id, b.label)
  return brands
}

export function campaignBrand(campaign?: { brand?: CampaignBrand } | null): CampaignBrand {
  return campaign?.brand || 'socialchamps'
}

export function brandLabel(brand: CampaignBrand) {
  return brandLabels.get(brand) || brand.replace(/^custom-/, '')
}

export type LinkedInCampaign = {
  id: string
  name: string
  brand?: CampaignBrand
  brand_label?: string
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
  form_fill_enabled?: boolean
  authorized_outreach?: boolean
  email_fallback_enabled?: boolean
  authorized_email_outreach?: boolean
  email_follow_up_days?: number[]
  sender_name?: string
  sender_email?: string
  sender_phone?: string
  sender_company?: string
  sender_website?: string
  message_subject?: string
  message_template?: string
  ai_prompt?: string
  email_ai_prompt?: string
  pending_changes?: boolean
  submission_total?: number
  submission_completed?: number
  status: string
  total_comments: number
  total_unique_authors: number
  enriched_count: number
  created_at: string
  updated_at?: string
  error?: string
}

export type LeadRelevance = 'relevant' | 'not_relevant' | ''

export type LinkedInLead = {
  id: string
  relevance?: LeadRelevance
  campaign_id: string
  campaign_name?: string
  daily_campaign?: boolean
  target_profile?: { url?: string | null; name?: string | null }
  also_commented?: { url?: string | null; name?: string | null }[]
  name?: string | null
  linkedin_profile?: string | null
  job_title?: string | null
  company?: string | null
  comment_text?: string | null
  post_content?: string | null
  original_post_url?: string | null
  post_date?: string | null
  comment_date?: string | null
  crawl_date?: string | null
  business_email?: string | null
  website?: string | null
  enrichment_status?: string | null
  outreach_company?: string | null
  outreach_website?: string | null
  company_source?: string | null
  website_source?: string | null
  form_submit_status?: string | null
  form_submit_message?: string | null
  email_to?: string | null
  email_source?: string | null
  email_status?: string | null
  email_step?: number | null
  email_error?: string | null
  email_subject?: string | null
  email_message?: string | null
  email_sent_at?: string | null
  next_email_at?: string | null
  email_sequence_active?: boolean
  email_tracking?: boolean
  email_opened_at?: string | null
  email_open_count?: number | null
  email_last_opened_at?: string | null
  email_profile_clicked_at?: string | null
  email_profile_click_count?: number | null
  email_last_profile_clicked_at?: string | null
  email_history?: {
    step?: number
    sent_at?: string
    to?: string
    subject?: string
    status?: string
    opened_at?: string
    last_opened_at?: string
    open_count?: number
    profile_clicked_at?: string
    last_profile_clicked_at?: string
    profile_click_count?: number
  }[]
  submit_page_message?: string | null
  form_qualification_detail?: string | null
  generated_message?: string | null
  form_tracking?: boolean
  form_clicked_at?: string | null
  form_last_clicked_at?: string | null
  form_click_count?: number | null
  ai_message_status?: string | null
  ai_message_error?: string | null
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
  industry_category_id?: number | null
  industry_category?: string | null
  industry_status?: string | null
  industry_reason?: string | null
  noise_keywords?: string[]
  release_outreach?: string
}

export type TrackingStatus = 'not_opened' | 'opened' | 'clicked' | 'bounced'

type TrackingActivity = {
  subject: string
  sent_at: string | null
  opened_at: string | null
  last_opened_at: string | null
  open_count: number
  clicked_at: string | null
  last_clicked_at: string | null
  click_count: number
}

export type TrackedLead = TrackingActivity & {
  id: string
  name: string
  company: string
  email: string
  status: TrackingStatus
  last_activity_at: string | null
  bounce_reason?: string
  campaign_id?: string
  campaign_name?: string
  emails: (TrackingActivity & { step: number })[]
}

export type TrackedForm = {
  id: string
  name: string
  company: string
  website: string
  campaign_id: string
  campaign_name?: string
  sent_at: string | null
  clicked_at: string | null
  last_clicked_at: string | null
  click_count: number
}

export type FormTrackingReport = {
  summary: { tracked_leads: number; clicked: number; not_clicked: number; click_rate: number; total_clicks: number; filtered_clicks: number }
  items: TrackedForm[]
}

export type TrackingReport = {
  enabled: boolean
  forms?: FormTrackingReport
  min_open_delay_seconds?: number
  summary: {
    tracked_leads: number
    delivered_leads: number
    bounced: number
    filtered_opens: number
    tracked_emails: number
    untracked_leads: number
    opened: number
    not_opened: number
    clicked: number
    open_rate: number
    click_rate: number
    total_opens: number
    total_clicks: number
  }
  steps: { step: number; sent: number; opened: number; clicked: number; open_rate: number; click_rate: number }[]
  items: TrackedLead[]
}

export type ReportGroup = {
  id?: string
  name: string
  leads: number
  forms: number
  emailed: number
  bounced: number
  tracked: number
  opened: number
  clicked: number
  open_rate: number
}

export type LinkedInReport = {
  campaigns: number
  leads: number
  reached: number
  reach_rate: number
  forms_filled: number
  form_rate: number
  emails_sent: number
  total_emails: number
  bounced: number
  bounce_rate: number
  sequences_active: number
  funnel: { label: string; count: number }[]
  form_chart: LeadReport
  email_chart: LeadReport
  engagement_chart: LeadReport
  form_engagement_chart?: LeadReport
  relevance_chart: LeadReport
  bounce_chart: LeadReport
  source_chart: LeadReport
  trend: { date: string; leads: number; emails: number; opens: number }[]
  by_campaign: ReportGroup[]
  by_category: ReportGroup[]
  by_profile: ReportGroup[]
  tracking: TrackingReport
}

export type LinkedInStats = {
  total_campaigns: number
  total_comments: number
  total_unique_authors: number
  enriched_leads: number
  forms_filled?: number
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
  follow_up_hour?: number
  gemini_configured?: boolean
  smtp_configured?: boolean
  email_follow_up_days?: number[]
  email_max_sends?: number
  default_ai_prompt?: string
  default_email_ai_prompt?: string
  brand_prompts?: Partial<Record<CampaignBrand, { ai_prompt: string; email_ai_prompt: string }>>
  industry_categories?: { id: number; label: string }[]
}

// The same config with the default prompts of one brand.
export function brandConfig(config: LinkedInConfig | null, brand: CampaignBrand, brands: BrandOption[] = []): LinkedInConfig | null {
  if (!config || brand === 'socialchamps') return config
  const prompts = config.brand_prompts?.[brand] || brands.find(b => b.id === brand)
  return { ...config, default_ai_prompt: prompts?.ai_prompt || '', default_email_ai_prompt: prompts?.email_ai_prompt || '' }
}

export const INDUSTRY_CATEGORIES = [
  { id: 1, label: 'E-commerce & D2C Retail' },
  { id: 2, label: 'SaaS & Software' },
  { id: 3, label: 'IT Services & Tech Consulting' },
  { id: 4, label: 'Healthcare & Wellness' },
  { id: 5, label: 'Real Estate & Construction' },
  { id: 6, label: 'Financial Services & FinTech' },
  { id: 7, label: 'Legal & Professional Services' },
  { id: 8, label: 'Education & EdTech' },
  { id: 9, label: 'Hospitality, Travel & Food' },
  { id: 10, label: 'Home & Local Trades' },
  { id: 11, label: 'Manufacturing & Industrial' },
  { id: 12, label: 'Automotive & Mobility' },
  { id: 13, label: 'Media, Entertainment & Creators' },
  { id: 14, label: 'Non-Profit, Government & Associations' },
]

export function industryCategoryLabel(lead: { industry_category?: string | null; industry_status?: string | null }) {
  if (lead.industry_category?.trim()) return lead.industry_category.trim()
  if (lead.industry_status === 'no_website') return '—'
  if (lead.industry_status === 'uncategorized') return 'Uncategorized'
  if (lead.industry_status === 'failed') return 'Retry pending'
  return '—'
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

export type LinkedInOutreachPayload = {
  form_fill_enabled: boolean
  authorized_outreach: boolean
  email_fallback_enabled: boolean
  authorized_email_outreach: boolean
  email_follow_up_days: number[]
  sender_name: string
  sender_email: string
  sender_phone: string
  sender_company: string
  sender_website: string
  message_subject: string
  message_template: string
  ai_prompt: string
  email_ai_prompt: string
}

export type LinkedInCampaignEditPayload = LinkedInOutreachPayload & {
  name: string
  target_profile_urls: string[]
  enrich_contacts: boolean
}

export type LinkedInCampaignPayload = LinkedInCampaignEditPayload & { timezone: string; brand: CampaignBrand }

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

export function formatHour(hour = 17) {
  return `${hour % 12 || 12}:00 ${hour < 12 ? 'AM' : 'PM'}`
}

export function campaignStatus(campaign: LinkedInCampaign) {
  const active = ['pending', 'queued', 'running', 'enriching', 'processing_submissions'].includes(campaign.status)
  if (isDaily(campaign) && !campaign.schedule_enabled && !active) return 'paused'
  return campaign.status
}

export function scheduleLabel(campaign: LinkedInCampaign) {
  if (!isDaily(campaign)) return ''
  const edits = campaign.pending_changes ? ' · Edits apply next run' : ''
  if (!campaign.schedule_enabled) return `Daily schedule paused${edits}`
  const daily = `Daily at ${formatHour(campaign.schedule_hour)}`
  if (!campaign.next_run_at) return `${daily}${edits}`
  const next = new Date(campaign.next_run_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
  return `${daily} · Next ${next}${edits}`
}

export function formFillStatusLabel(status?: string | null) {
  const value = status || 'not_requested'
  if (value === 'confirmed' || value === 'attempted' || value === 'submitted') return 'Submitted'
  if (value === 'needs_review') return 'Needs review'
  if (value === 'skipped' || value === 'already_submitted') return 'Skipped'
  if (value === 'failed' || value === 'timeout') return 'Failed'
  if (value === 'no_form') return 'No form'
  if (value === 'no_website') return 'No website'
  if (value === 'queued') return 'Queued'
  if (value === 'not_requested') return 'Not requested'
  return value.split('_').join(' ')
}

export function emailSourceLabel(source?: string | null) {
  const value = (source || '').trim()
  if (value === 'post') return 'LinkedIn post'
  if (value === 'website_crawl') return 'Company website'
  if (value === 'ai_post') return 'Gemini search, LinkedIn post'
  if (value === 'ai_website') return 'Gemini search, company website'
  if (value === 'ai') return 'Gemini search'
  if (value === 'harvest_email') return 'Harvest email search'
  if (value === 'leads_scraper') return 'Peakydev leads scraper'
  if (value === 'memo23_email') return 'Memo23 LinkedIn email finder'
  if (value === 'bulkleads_email') return 'Bulkleads LinkedIn email finder'
  if (value === 'pnda_email') return 'PNDA name and domain email finder'
  if (value === 'domain_email') return 'Domain email finder'
  if (value === 'enrichment') return 'Profile enrichment'
  return value ? value.split('_').join(' ') : ''
}

export function emailStatusLabel(status?: string | null, step?: number | null, max = 4) {
  const value = status || 'not_requested'
  if (value === 'sent') return step ? `Sent (${step})` : 'Sent'
  if (value === 'queued' || value === 'sending') return 'Queued'
  if (value === 'failed') return 'Failed'
  if (value === 'no_email') return 'No email'
  if (value === 'skipped') return 'Skipped'
  if (value === 'stopped') return 'Stopped'
  if (value === 'bounced') return 'Bounced'
  if (value === 'not_requested') return 'Not requested'
  return value.split('_').join(' ')
}

export function emailStatusPillClass(status?: string | null) {
  const value = status || 'not_requested'
  if (value === 'sent') return 'completed'
  if (value === 'failed' || value === 'bounced') return 'failed'
  if (value === 'queued' || value === 'sending') return 'queued'
  return 'queued'
}

export function emailEngagementLabel(lead: {
  email_status?: string | null
  email_tracking?: boolean
  email_opened_at?: string | null
  email_open_count?: number | null
  email_profile_clicked_at?: string | null
  email_profile_click_count?: number | null
}) {
  if (!lead.email_tracking || (lead.email_status !== 'sent' && lead.email_status !== 'stopped')) return ''
  const parts = [lead.email_opened_at ? 'Opened' : 'Not opened']
  if (lead.email_open_count && lead.email_open_count > 1) parts[0] = `Opened (${lead.email_open_count})`
  if (lead.email_profile_clicked_at) {
    parts.push(lead.email_profile_click_count && lead.email_profile_click_count > 1
      ? `Profile clicked (${lead.email_profile_click_count})`
      : 'Profile clicked')
  }
  return parts.join(' · ')
}

export function formFillPillClass(status?: string | null) {
  const value = status || 'not_requested'
  if (['confirmed', 'attempted', 'submitted'].includes(value)) return 'completed'
  if (value === 'failed' || value === 'timeout') return 'failed'
  if (value === 'queued') return 'queued'
  return 'queued'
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
  campaigns: async (token: string) => {
    const list = await request<LinkedInCampaign[]>(token, '/linkedin/campaigns')
    rememberBrands(list.filter(c => c.brand && c.brand_label).map(c => ({ id: c.brand!, label: c.brand_label! })))
    return list
  },
  brands: async (token: string) => rememberBrands(await request<BrandOption[]>(token, '/linkedin/brands')),
  createBrand: async (token: string, payload: NewBrandPayload) =>
    rememberBrands([await request<BrandOption>(token, '/linkedin/brands', { method: 'POST', body: JSON.stringify(payload) })])[0],
  campaign: (token: string, id: string) => request<LinkedInCampaign>(token, `/linkedin/campaigns/${id}`),
  createCampaign: (token: string, payload: LinkedInCampaignPayload) =>
    request<{ id: string; message: string }>(token, '/linkedin/campaigns', { method: 'POST', body: JSON.stringify(payload) }),
  startCampaign: (token: string, id: string) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}/start`, { method: 'POST' }),
  profiles: (token: string, campaignId = '', brand = '') =>
    request<LinkedInProfileOption[]>(token, `/linkedin/profiles${campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : brand ? `?brand=${brand}` : ''}`),
  editCampaign: (token: string, id: string, payload: LinkedInCampaignEditPayload) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  setRelevance: (token: string, leadId: string, relevance: LeadRelevance) =>
    request<{ id: string; relevance: LeadRelevance }>(token, `/linkedin/leads/${leadId}/relevance`, { method: 'PATCH', body: JSON.stringify({ relevance }) }),
  deleteCampaign: (token: string, id: string) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}`, { method: 'DELETE' }),
  setSchedule: (token: string, id: string, enabled: boolean, outreach?: LinkedInOutreachPayload) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}/schedule`, {
      method: 'POST',
      body: JSON.stringify({ enabled, ...(outreach || {}) }),
    }),
  cancelCampaign: (token: string, id: string) =>
    request<{ id: string; message: string }>(token, `/linkedin/campaigns/${id}/cancel`, { method: 'POST' }),
  results: (token: string, id: string, params: URLSearchParams) =>
    request<LinkedInLeadPage>(token, `/linkedin/campaigns/${id}/results?${params}`),
  tracking: (token: string, id = '', brand = '') =>
    request<TrackingReport>(token, id ? `/linkedin/campaigns/${id}/tracking` : `/linkedin/tracking${brand ? `?brand=${brand}` : ''}`),
  noise: (token: string, params: URLSearchParams) => request<LinkedInLeadPage>(token, `/linkedin/noise?${params}`),
  releaseLead: (token: string, leadId: string) =>
    request<{ id: string; message: string }>(token, `/linkedin/leads/${leadId}/release`, { method: 'POST' }),
  report: (token: string, params: URLSearchParams) => request<LinkedInReport>(token, `/linkedin/report?${params}`),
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
