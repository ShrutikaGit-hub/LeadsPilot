import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Check, ExternalLink, Globe2, Mail, Phone, UserRound, X } from 'lucide-react'
import { emailEngagementLabel, emailSourceLabel, emailStatusLabel, emailStatusPillClass, formFillPillClass, formFillStatusLabel, industryCategoryLabel, profileSlug, type LeadRelevance, type LinkedInLead } from '../../services/linkedinService'
import { ExpandableText, OtherInfo, externalHref, hostLabel, type InfoLink } from '../LeadCells'

// Line limits keep every collapsed row at about the same height.
const TEXT_LINES = 6
const STATUS_LINES = 3
// Below this table width the form fill status and detail share one column.
const SPLIT_FORM_MIN_WIDTH = 1150
const TABLE_MIN_WIDTH = 900
const POST_MIN_WIDTH = 150

function parseApiDate(value: string) {
  const text = value.trim()
  // Saved times are UTC. A string with no timezone would otherwise be read as local time.
  const normalized = text.includes('T') && !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(text) ? `${text}Z` : text
  return new Date(normalized)
}

function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = parseApiDate(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}

function text(value?: string | null) {
  return value && String(value).trim() ? value : '—'
}

function aiMessageText(lead: LinkedInLead) {
  if (lead.generated_message?.trim()) return lead.generated_message.trim()
  if (lead.ai_message_error?.trim()) return `AI message failed: ${lead.ai_message_error.trim()}`
  return ''
}

function emailBody(lead: LinkedInLead) {
  return lead.email_message?.trim() || ''
}

function formatDateTime(value?: string | null) {
  if (!value) return ''
  const date = parseApiDate(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
}

function EmailCell({ lead, onView }: { lead: LinkedInLead; onView: () => void }) {
  const status = lead.email_status || 'not_requested'
  const source = emailSourceLabel(lead.email_source)
  const parts = [
    lead.email_to?.trim() || '',
    source ? `From: ${source}` : '',
    emailEngagementLabel(lead),
    lead.email_error?.trim() || '',
    lead.email_sequence_active && lead.next_email_at ? `Next ${formatDateTime(lead.next_email_at)}` : '',
  ].filter(Boolean)
  const canView = Boolean(emailBody(lead) || lead.email_to || lead.email_history?.length)
  const label = emailStatusLabel(status, lead.email_step)
  return <div className="mergedStatusCell">
    {canView && <button type="button" className="aiMessageBtn" onClick={onView}>View email</button>}
    <span className={`pill ${emailStatusPillClass(status)}`} title={label}>{label}</span>
    {parts.length > 0 && <ExpandableText content={parts.join('\n')} lines={canView ? STATUS_LINES : STATUS_LINES + 2} className="compactCell" />}
  </div>
}

function formClickLabel(lead: LinkedInLead) {
  if (!lead.form_tracking) return ''
  return lead.form_clicked_at ? `Profile clicked (${Math.max(lead.form_click_count || 0, 1)})` : 'Profile not clicked'
}

function FormFillCell({ lead, onView, merged }: { lead: LinkedInLead; onView: () => void; merged: boolean }) {
  const status = lead.form_submit_status || 'not_requested'
  const message = aiMessageText(lead)
  const label = formFillStatusLabel(status)
  const detail = [formClickLabel(lead), merged ? formFillDetail(lead) : ''].filter(Boolean).join('\n')
  return <div className="mergedStatusCell">
    {message
      ? <button type="button" className="aiMessageBtn" onClick={onView}>View message</button>
      : <span className="faint noMessage">No AI message</span>}
    <span className={`pill ${formFillPillClass(status)}`} title={label}>{label}</span>
    {detail && <ExpandableText content={detail} lines={STATUS_LINES} className="compactCell" />}
  </div>
}

function RelevanceCell({ lead, onMark }: { lead: LinkedInLead; onMark: (lead: LinkedInLead, relevance: LeadRelevance) => void }) {
  const value = lead.relevance || ''
  // Clicking the active mark clears it.
  const mark = (next: LeadRelevance) => onMark(lead, value === next ? '' : next)
  return <div className="relevanceCell">
    <button type="button" className={`relevanceBtn yes ${value === 'relevant' ? 'active' : ''}`} aria-pressed={value === 'relevant'} onClick={() => mark('relevant')}><Check size={13} /> Relevant</button>
    <button type="button" className={`relevanceBtn no ${value === 'not_relevant' ? 'active' : ''}`} aria-pressed={value === 'not_relevant'} onClick={() => mark('not_relevant')}><X size={13} /> Not relevant</button>
  </div>
}

function Commenters({ lead }: { lead: LinkedInLead }) {
  const [expanded, setExpanded] = useState(false)
  const people = [lead.target_profile || {}, ...(lead.also_commented || [])].filter(p => p.url || p.name)
  if (!people.length) return <>—</>
  const shown = expanded ? people : people.slice(0, 3)
  return <div className="commenters">
    {shown.map((p, i) => p.url
      ? <a key={p.url} href={p.url} target="_blank" rel="noreferrer">{p.name || profileSlug(p.url)}</a>
      : <span key={i}>{p.name}</span>)}
    {people.length > 3 && <button type="button" className="readMoreBtn" aria-expanded={expanded} onClick={() => setExpanded(e => !e)}>
      {expanded ? 'Read less' : 'Read more'}
    </button>}
  </div>
}

function formFillDetail(lead: LinkedInLead) {
  const pageMessage = lead.submit_page_message?.trim() || ''
  const submissionDetail = (lead.form_submit_message || lead.form_qualification_detail || '').trim()
  return [
    pageMessage ? `Page message: ${pageMessage}` : '',
    submissionDetail ? `Submission detail: ${submissionDetail}` : '',
  ].filter(Boolean).join('\n')
}

function AiMessageModal({ lead, onClose }: { lead: LinkedInLead; onClose: () => void }) {
  const message = aiMessageText(lead)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <div className="modal aiMessageModal" role="dialog" aria-modal="true" aria-labelledby="linkedin-ai-message-title">
      <div className="modalHead">
        <div>
          <span className="eyebrow">AI MESSAGE</span>
          <h2 id="linkedin-ai-message-title">{text(lead.name || lead.lead?.name || lead.post?.author_name)}</h2>
        </div>
        <button type="button" className="close" onClick={onClose}>×</button>
      </div>
      {lead.form_tracking && <div className="emailPreviewMeta">
        <p><b>Profile link clicks:</b> {lead.form_clicked_at ? Math.max(lead.form_click_count || 0, 1) : 0}</p>
        {lead.form_clicked_at && <p><b>First clicked:</b> {formatDateTime(lead.form_clicked_at)}</p>}
        {lead.form_last_clicked_at && lead.form_last_clicked_at !== lead.form_clicked_at && <p><b>Latest click:</b> {formatDateTime(lead.form_last_clicked_at)}</p>}
      </div>}
      <p className={`aiMessageBody ${lead.generated_message ? '' : 'faint'}`}>{message || 'No AI message yet.'}</p>
    </div>
  </div>
}

function EmailModal({ lead, onClose }: { lead: LinkedInLead; onClose: () => void }) {
  const message = emailBody(lead)
  const history = lead.email_history || []
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <div className="modal aiMessageModal" role="dialog" aria-modal="true" aria-labelledby="linkedin-email-title">
      <div className="modalHead">
        <div>
          <span className="eyebrow">OUTREACH EMAIL</span>
          <h2 id="linkedin-email-title">{text(lead.name || lead.lead?.name || lead.post?.author_name)}</h2>
        </div>
        <button type="button" className="close" onClick={onClose}>×</button>
      </div>
      <div className="emailPreviewMeta">
        <p><b>To:</b> {lead.email_to || '—'}</p>
        {emailSourceLabel(lead.email_source) && <p><b>Found in:</b> {emailSourceLabel(lead.email_source)}</p>}
        {lead.email_subject && <p><b>Subject:</b> {lead.email_subject}</p>}
        <p><b>Category:</b> {industryCategoryLabel(lead)}</p>
        <p><b>Status:</b> {emailStatusLabel(lead.email_status, lead.email_step)}</p>
        {lead.email_sent_at && <p><b>Last sent:</b> {formatDateTime(lead.email_sent_at)}</p>}
        {lead.email_tracking && <p><b>Opened:</b> {lead.email_opened_at ? `${formatDateTime(lead.email_opened_at)}${lead.email_open_count && lead.email_open_count > 1 ? ` · ${lead.email_open_count} times` : ''}` : 'Not opened'}</p>}
        {lead.email_tracking && <p><b>Profile link:</b> {lead.email_profile_clicked_at ? `Clicked ${formatDateTime(lead.email_profile_clicked_at)}${lead.email_profile_click_count && lead.email_profile_click_count > 1 ? ` · ${lead.email_profile_click_count} times` : ''}` : 'Not clicked'}</p>}
        {lead.next_email_at && lead.email_sequence_active && <p><b>Next follow-up:</b> {formatDateTime(lead.next_email_at)}</p>}
        {lead.email_error && <p className="errorText">{lead.email_error}</p>}
      </div>
      <p className={`aiMessageBody ${message ? '' : 'faint'}`}>{message || 'No email content yet.'}</p>
      {history.length > 0 && <div className="emailHistory">
        <b>Send history</b>
        {history.map((item, index) => (
          <small key={`${item.step || index}-${item.sent_at || index}`}>
            Email {item.step || index + 1}{item.sent_at ? ` · ${formatDateTime(item.sent_at)}` : ''}{item.to ? ` · ${item.to}` : ''}{item.subject ? ` · ${item.subject}` : ''}{item.opened_at ? ` · Opened ${formatDateTime(item.opened_at)}` : ''}{item.profile_clicked_at ? ` · Profile clicked ${formatDateTime(item.profile_clicked_at)}` : ''}
          </small>
        ))}
      </div>}
    </div>
  </div>
}

export default function LinkedInLeadsTable({ leads, showCampaignMeta = false, onMark }: {
  leads: LinkedInLead[]
  showCampaignMeta?: boolean
  onMark: (lead: LinkedInLead, relevance: LeadRelevance) => void
}) {
  const [openLead, setOpenLead] = useState<LinkedInLead | null>(null)
  const [openEmail, setOpenEmail] = useState<LinkedInLead | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const hasLeads = leads.length > 0
  useLayoutEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const measure = () => setWidth(el.clientWidth)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [hasLeads])
  if (!leads.length) {
    return <div className="empty compact"><h3>No LinkedIn leads yet</h3><p>When a campaign completes, original post authors will appear here.</p></div>
  }
  const showCommenter = leads.some(lead => lead.daily_campaign)
  const merged = width < SPLIT_FORM_MIN_WIDTH + (showCampaignMeta ? 80 : 0) + (showCommenter ? 80 : 0)
  // Pixel widths. Short columns stay compact and Post content takes the remaining space.
  const columns: [string, number][] = [
    ['DATE', 66],
    ...(showCampaignMeta ? [['CAMPAIGN', 80] as [string, number]] : []),
    ...(showCommenter ? [['COMMENTED BY', 80] as [string, number]] : []),
    ['NAME', 82],
    ['JOB TITLE', 92],
    ['COMPANY', 84],
    ['CATEGORY', 94],
    ['POST CONTENT', 0],
    ['OTHER INFORMATION', 132],
    ...(merged ? [['FORM FILL', 116] as [string, number]] : [['FORM FILL', 96], ['FORM FILL DETAIL', 120]] as [string, number][]),
    ['EMAIL', 116],
    ['RELEVANCE', 92],
  ]
  const fixed = columns.reduce((sum, [, px]) => sum + px, 0)
  const available = Math.max(width, TABLE_MIN_WIDTH)
  const scale = Math.min(1, (available - POST_MIN_WIDTH) / fixed)
  const columnWidth = (px: number) => (px ? px * scale : available - fixed * scale)
  return <>
    <div className="tableWrap" ref={wrapRef}>
      <table className="leadsTable withMeta linkedinFitTable">
        <colgroup>{columns.map(([name, weight]) => <col key={name} style={{ width: `${(columnWidth(weight) / available) * 100}%` }} />)}</colgroup>
        <thead>
          <tr>{columns.map(([name]) => <th key={name}>{name}</th>)}</tr>
        </thead>
        <tbody>
          {leads.map(lead => {
            const profile = lead.linkedin_profile || lead.lead?.linkedin_url || lead.post?.author_linkedin_url
            const postUrl = lead.original_post_url || lead.post?.url
            const website = lead.outreach_website || lead.website || lead.enrichment?.company_website
            const email = lead.email_to || lead.business_email || lead.enrichment?.business_email
            const phone = lead.enrichment?.business_phone
            const postContent = lead.post_content || lead.post?.content
            const company = lead.outreach_company || lead.company || lead.lead?.company || lead.enrichment?.company_name
            const links: InfoLink[] = []
            if (profile) links.push({ key: 'profile', href: profile, label: 'Profile', icon: <UserRound size={13} />, external: true })
            if (postUrl) links.push({ key: 'post', href: postUrl, label: 'Open post', icon: <ExternalLink size={13} />, external: true })
            if (email) links.push({ key: 'email', href: `mailto:${email}`, label: email, icon: <Mail size={13} /> })
            if (phone) links.push({ key: 'phone', href: `tel:${phone}`, label: phone, icon: <Phone size={13} /> })
            if (website) links.push({ key: 'website', href: externalHref(website), label: hostLabel(website), title: website, icon: <Globe2 size={13} />, external: true })
            return <tr key={lead.id}>
              <td><ExpandableText content={formatDate(lead.crawl_date || lead.created_at)} lines={TEXT_LINES} className="shortCell" /></td>
              {showCampaignMeta && <td><ExpandableText content={lead.campaign_name || '—'} lines={TEXT_LINES} className="shortCell" /></td>}
              {showCommenter && <td><Commenters lead={lead} /></td>}
              <td><ExpandableText content={text(lead.name || lead.lead?.name || lead.post?.author_name)} lines={TEXT_LINES} className="shortCell" /></td>
              <td><ExpandableText content={text(lead.job_title || lead.lead?.job_title || lead.enrichment?.job_title)} lines={TEXT_LINES} className="shortCell" /></td>
              <td><ExpandableText content={text(company)} lines={TEXT_LINES} className="shortCell" /></td>
              <td title={lead.industry_reason || undefined}><ExpandableText content={industryCategoryLabel(lead)} lines={TEXT_LINES} className="shortCell" /></td>
              <td><ExpandableText content={postContent} lines={TEXT_LINES} /></td>
              <td><OtherInfo links={links} limit={4} /></td>
              <td><FormFillCell lead={lead} merged={merged} onView={() => setOpenLead(lead)} /></td>
              {!merged && <td><ExpandableText content={formFillDetail(lead)} lines={TEXT_LINES} className="compactCell" /></td>}
              <td><EmailCell lead={lead} onView={() => setOpenEmail(lead)} /></td>
              <td><RelevanceCell lead={lead} onMark={onMark} /></td>
            </tr>
          })}
        </tbody>
      </table>
    </div>
    {openLead && <AiMessageModal lead={openLead} onClose={() => setOpenLead(null)} />}
    {openEmail && <EmailModal lead={openEmail} onClose={() => setOpenEmail(null)} />}
  </>
}
