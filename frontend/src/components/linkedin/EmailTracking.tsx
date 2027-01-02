import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, FileText, Mail, MailOpen, MailX, MousePointerClick, RefreshCw, Search } from 'lucide-react'
import { linkedinService, type FormTrackingReport, type TrackedLead, type TrackingReport, type TrackingStatus } from '../../services/linkedinService'

const STATUS: Record<TrackingStatus, { label: string; pill: string }> = {
  clicked: { label: 'Profile clicked', pill: 'completed' },
  opened: { label: 'Opened', pill: 'enriching' },
  not_opened: { label: 'Not opened', pill: 'queued' },
  bounced: { label: 'Bounced', pill: 'failed' },
}

function when(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
}

const stepLabel = (step: number) => step <= 1 ? 'First email' : `Follow-up ${step - 1}`
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`
const times = (count: number) => plural(count, 'time')

function matches(lead: TrackedLead, filter: string) {
  if (filter === 'opened') return Boolean(lead.opened_at)
  if (filter === 'clicked') return Boolean(lead.clicked_at)
  if (filter === 'not_opened') return lead.status === 'not_opened'
  if (filter === 'bounced') return lead.status === 'bounced'
  return true
}

function Activity({ count, first, last }: { count: number; first: string | null; last: string | null }) {
  if (!first) return <span className="faint">—</span>
  return <div className="statusCell">
    <b>{times(Math.max(count, 1))}</b>
    <small>{when(first)}</small>
    {last && last !== first && <small>Latest {when(last)}</small>}
  </div>
}

function FormTracking({ report, delay, showCampaign, loading, error, onRefresh }: {
  report: FormTrackingReport; delay: number; showCampaign: boolean; loading: boolean; error: string; onRefresh: () => void
}) {
  const [filter, setFilter] = useState('')
  const [search, setSearch] = useState('')
  const s = report.summary
  const term = search.trim().toLowerCase()
  const rows = report.items.filter(lead => (!filter || (filter === 'clicked') === Boolean(lead.clicked_at))
    && (!term || [lead.name, lead.company, lead.website, lead.campaign_name || ''].some(v => v.toLowerCase().includes(term))))
  const cards = [
    { value: '', label: 'Tracked forms', count: s.tracked_leads, note: 'Submitted with a tracked link', icon: <FileText size={14} /> },
    { value: 'clicked', label: 'Profile link clicked', count: s.clicked, note: `${s.click_rate}% · ${plural(s.total_clicks, 'total click')}`, icon: <MousePointerClick size={14} /> },
    { value: 'not_clicked', label: 'Not clicked', count: s.not_clicked, note: 'No click recorded', icon: <MailX size={14} /> },
  ]
  return <>
    <section className="stats trackingStats">
      {cards.map(card => <button type="button" key={card.label} className={`stat ${filter === card.value ? 'selected' : ''}`} aria-pressed={filter === card.value} onClick={() => setFilter(card.value)}>
        <span>{card.label}</span><strong>{card.count}</strong><small>{card.icon} {card.note}</small>
      </button>)}
    </section>
    <p className="trackingNote">
      Contact forms only show clicks on the company profile link. Clicks from known scanners and in the first {delay} seconds after submitting are left out.
      {s.filtered_clicks > 0 && ` ${plural(s.filtered_clicks, 'likely false click')} removed.`}
    </p>
    <div className="filterRow">
      <label className="inlineField searchField"><Search size={14} />
        <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search name, company, or website" aria-label="Form tracking search" />
      </label>
      <button type="button" className="secondary" disabled={loading} onClick={onRefresh}><RefreshCw size={14} /> Refresh</button>
      <small className="filterCount">{rows.length} of {s.tracked_leads}</small>
    </div>
    {error && <p className="trackingNote errorText">{error}</p>}
    {rows.length === 0
      ? <div className="empty compact">
        {s.tracked_leads === 0
          ? <><FileText size={24} /><h3>No tracked forms yet</h3><p>Profile link clicks will appear here after new contact forms are submitted.</p></>
          : <><Search size={24} /><h3>No matching leads</h3><p>Try a different search or status.</p></>}
      </div>
      : <div className="tableWrap">
        <table className="leadsTable trackingTable">
          <thead><tr><th>LEAD</th>{showCampaign && <th>CAMPAIGN</th>}<th>WEBSITE</th><th>STATUS</th><th>SUBMITTED</th><th>PROFILE CLICKS</th></tr></thead>
          <tbody>
            {rows.map(lead => <tr key={lead.id}>
              <td>{lead.name || '—'}<small className="trackingSub">{lead.company}</small></td>
              {showCampaign && <td>{lead.campaign_name || '—'}</td>}
              <td>{lead.website || '—'}</td>
              <td><span className={`pill ${lead.clicked_at ? 'completed' : 'queued'}`}>{lead.clicked_at ? 'Profile clicked' : 'Not clicked'}</span></td>
              <td>{when(lead.sent_at)}</td>
              <td><Activity count={lead.click_count} first={lead.clicked_at} last={lead.last_clicked_at} /></td>
            </tr>)}
          </tbody>
        </table>
      </div>}
  </>
}

export default function EmailTracking({ token, campaignId = '', brand = '', showCampaign = false }: { token: string; campaignId?: string; brand?: string; showCampaign?: boolean }) {
  const [report, setReport] = useState<TrackingReport | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [filter, setFilter] = useState('')
  const [search, setSearch] = useState('')
  const [expanded, setExpanded] = useState('')
  const [channel, setChannel] = useState<'email' | 'forms'>('email')
  const alive = useRef(true)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await linkedinService.tracking(token, campaignId, brand)
      if (alive.current) { setReport(data); setError('') }
    } catch (err: any) {
      if (alive.current) setError(err.message || 'Could not load email tracking')
    } finally {
      if (alive.current) setLoading(false)
    }
  }, [token, campaignId, brand])

  useEffect(() => {
    alive.current = true
    load()
    const timer = window.setInterval(load, 60000)
    return () => { alive.current = false; window.clearInterval(timer) }
  }, [load])

  if (!report) {
    return <div className="empty compact">
      {error ? <><h3>Could not load tracking</h3><p>{error}</p><button type="button" className="secondary" onClick={load}>Try again</button></> : <p>Loading email tracking…</p>}
    </div>
  }

  const s = report.summary
  const term = search.trim().toLowerCase()
  const rows = report.items.filter(lead => matches(lead, filter)
    && (!term || [lead.name, lead.company, lead.email, lead.subject, lead.campaign_name || ''].some(v => v.toLowerCase().includes(term))))
  const cards = [
    { value: '', label: 'Tracked leads', count: s.tracked_leads, note: `${plural(s.tracked_emails, 'email')} sent${s.bounced ? ` · ${s.bounced} bounced` : ''}`, icon: <Mail size={14} /> },
    { value: 'opened', label: 'Opened', count: s.opened, note: `${s.open_rate}% · ${plural(s.total_opens, 'total open')}`, icon: <MailOpen size={14} /> },
    { value: 'not_opened', label: 'Not opened', count: s.not_opened, note: 'No open recorded', icon: <MailX size={14} /> },
    { value: 'clicked', label: 'Profile link clicked', count: s.clicked, note: `${s.click_rate}% · ${plural(s.total_clicks, 'total click')}`, icon: <MousePointerClick size={14} /> },
  ]

  const tabs = report.forms && <div className="adminTabs campaignViewTabs">
    <button type="button" className={`secondary ${channel === 'email' ? 'activeTab' : ''}`} aria-pressed={channel === 'email'} onClick={() => setChannel('email')}><Mail size={15} /> Emails ({s.tracked_leads})</button>
    <button type="button" className={`secondary ${channel === 'forms' ? 'activeTab' : ''}`} aria-pressed={channel === 'forms'} onClick={() => setChannel('forms')}><FileText size={15} /> Contact forms ({report.forms.summary.tracked_leads})</button>
  </div>

  if (channel === 'forms' && report.forms) {
    return <div className="emailTracking">
      {tabs}
      {!report.enabled && <p className="trackingNote">Tracking is off on this server. Set PUBLIC_BASE_URL in backend/.env to track new forms.</p>}
      <FormTracking report={report.forms} delay={report.min_open_delay_seconds ?? 60} showCampaign={showCampaign} loading={loading} error={error} onRefresh={load} />
    </div>
  }

  return <div className="emailTracking">
    {tabs}
    {!report.enabled && <p className="trackingNote">Tracking is off on this server. Set PUBLIC_BASE_URL in backend/.env to track new emails.</p>}
    <section className="stats trackingStats">
      {cards.map(card => <button type="button" key={card.label} className={`stat ${filter === card.value ? 'selected' : ''}`} aria-pressed={filter === card.value} onClick={() => setFilter(card.value)}>
        <span>{card.label}</span><strong>{card.count}</strong><small>{card.icon} {card.note}</small>
      </button>)}
    </section>
    <p className="trackingNote">
      Opens from bounced emails, known scanners, and the first {report.min_open_delay_seconds ?? 60} seconds after sending are left out. Rates use delivered leads only.
      {s.filtered_opens > 0 && ` ${plural(s.filtered_opens, 'likely false open')} removed.`}
      {' '}Viewing a sent email in your own mailbox can still count as an open.
      {s.untracked_leads > 0 && ` ${s.untracked_leads} ${s.untracked_leads === 1 ? 'lead was' : 'leads were'} emailed without tracking and ${s.untracked_leads === 1 ? 'is' : 'are'} not included.`}
    </p>
    {report.steps.length > 0 && <div className="trackingSteps">
      {report.steps.map(step => <div key={step.step}>
        <b>{stepLabel(step.step)}</b>
        <span>{step.sent} sent · {step.opened} opened ({step.open_rate}%) · {step.clicked} clicked ({step.click_rate}%)</span>
      </div>)}
    </div>}
    <div className="filterRow">
      <label className="inlineField searchField"><Search size={14} />
        <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search name, company, email, or subject" aria-label="Tracking search" />
      </label>
      <label className="inlineField">
        <select aria-label="Tracking status" value={filter} onChange={e => setFilter(e.target.value)}>
          <option value="">All tracked</option>
          <option value="opened">Opened</option>
          <option value="not_opened">Not opened</option>
          <option value="clicked">Profile clicked</option>
          <option value="bounced">Bounced</option>
        </select>
      </label>
      <button type="button" className="secondary" disabled={loading} onClick={load}><RefreshCw size={14} /> Refresh</button>
      <small className="filterCount">{rows.length} of {s.tracked_leads}</small>
    </div>
    {error && <p className="trackingNote errorText">{error}</p>}
    {rows.length === 0
      ? <div className="empty compact">
        {s.tracked_leads === 0
          ? <><Mail size={24} /><h3>No tracked emails yet</h3><p>Opens and profile link clicks will appear here after tracked emails are sent.</p></>
          : <><Search size={24} /><h3>No matching leads</h3><p>Try a different search or status.</p></>}
      </div>
      : <div className="tableWrap">
        <table className="leadsTable trackingTable">
          <thead><tr><th>LEAD</th>{showCampaign && <th>CAMPAIGN</th>}<th>EMAIL</th><th>STATUS</th><th>LAST SENT</th><th>OPENS</th><th>PROFILE CLICKS</th><th>LAST ACTIVITY</th></tr></thead>
          <tbody>
            {rows.map(lead => {
              const open = expanded === lead.id
              const status = STATUS[lead.status] || STATUS.not_opened
              return <Fragment key={lead.id}>
                <tr>
                  <td>
                    <button type="button" className="trackingToggle" aria-expanded={open} onClick={() => setExpanded(open ? '' : lead.id)}>
                      {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}{lead.name || '—'}
                    </button>
                    <small className="trackingSub">{lead.company}</small>
                  </td>
                  {showCampaign && <td>{lead.campaign_name || '—'}</td>}
                  <td>{lead.email}<small className="trackingSub">{lead.subject}</small></td>
                  <td><span className={`pill ${status.pill}`}>{status.label}</span>{lead.bounce_reason ? <small className="trackingSub">{lead.bounce_reason}</small> : null}</td>
                  <td>{when(lead.sent_at)}</td>
                  <td><Activity count={lead.open_count} first={lead.opened_at} last={lead.last_opened_at} /></td>
                  <td><Activity count={lead.click_count} first={lead.clicked_at} last={lead.last_clicked_at} /></td>
                  <td>{when(lead.last_activity_at)}</td>
                </tr>
                {open && lead.emails.map(email => <tr key={email.step} className="trackingDetail">
                  <td>{stepLabel(email.step)}</td>
                  {showCampaign && <td />}
                  <td>{email.subject}</td>
                  <td />
                  <td>{when(email.sent_at)}</td>
                  <td><Activity count={email.open_count} first={email.opened_at} last={email.last_opened_at} /></td>
                  <td><Activity count={email.click_count} first={email.clicked_at} last={email.last_clicked_at} /></td>
                  <td />
                </tr>)}
              </Fragment>
            })}
          </tbody>
        </table>
      </div>}
  </div>
}
