import { useEffect, useState } from 'react'
import { Download, FileCheck2, Mail, MailX, RefreshCw, Target, Users } from 'lucide-react'
import ReportChart, { CheckboxMultiSelect, type LeadReport } from '../../components/ReportChart'
import { brandLabel, emailSourceLabel, type CampaignBrand, linkedinService, type LinkedInCampaign, type LinkedInReport } from '../../services/linkedinService'

const TREND = [
  { key: 'leads', label: 'Leads collected', color: '#3269a8' },
  { key: 'emails', label: 'Emails sent', color: '#c4922a' },
  { key: 'opens', label: 'Emails opened', color: '#16845c' },
] as const

const GROUPS = [
  { key: 'by_campaign', label: 'Campaign' },
  { key: 'by_category', label: 'Category' },
  { key: 'by_profile', label: 'Commented by' },
] as const

function ChartPanel({ title, note, chart, totalLabel }: { title: string; note: string; chart: LeadReport; totalLabel?: string }) {
  return <section className="panel reportPanel">
    <div className="panelHead"><div><h2>{title}</h2><p>{note}</p></div></div>
    <ReportChart report={chart} totalLabel={totalLabel} />
  </section>
}

function csvCell(value: string | number) {
  let text = String(value)
  if (/^[=+\-@]/.test(text)) text = `'${text}`
  return `"${text.replace(/"/g, '""')}"`
}

function exportCsv(report: LinkedInReport, brand: CampaignBrand) {
  const rows: (string | number)[][] = [['Group', 'Name', 'Leads', 'Forms filled', 'Emailed', 'Bounced', 'Tracked delivered', 'Opened', 'Open rate %', 'Profile clicked']]
  for (const group of GROUPS) {
    for (const r of report[group.key]) rows.push([group.label, r.name, r.leads, r.forms, r.emailed, r.bounced, r.tracked, r.opened, r.open_rate, r.clicked])
  }
  const url = URL.createObjectURL(new Blob(['\ufeff' + rows.map(r => r.map(csvCell).join(',')).join('\n')], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `leadpilot-${brand}-linkedin-report.csv`
  link.click()
  URL.revokeObjectURL(url)
}

export default function LinkedInReportPage({ token, brand, campaigns }: { token: string; brand: CampaignBrand; campaigns: LinkedInCampaign[] }) {
  const [report, setReport] = useState<LinkedInReport | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [campaignIds, setCampaignIds] = useState<string[]>([])
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    const params = new URLSearchParams({ brand })
    if (campaignIds.length) params.set('campaign_ids', campaignIds.join(','))
    if (fromDate) params.set('from_date', fromDate)
    if (toDate) params.set('to_date', toDate)
    setLoading(true)
    linkedinService.report(token, params)
      .then(data => { if (!cancelled) { setReport(data); setError('') } })
      .catch((err: any) => { if (!cancelled) setError(err.message || 'Could not load the LinkedIn report') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token, brand, campaignIds, fromDate, toDate, reload])

  const active = Boolean(campaignIds.length || fromDate || toDate)
  const filters = <div className="filterBar">
    <label className="inlineField">From<input type="date" value={fromDate} onChange={e => setFromDate(e.target.value)} /></label>
    <label className="inlineField">To<input type="date" value={toDate} onChange={e => setToDate(e.target.value)} /></label>
    <CheckboxMultiSelect options={campaigns.map(c => ({ value: c.id, label: c.name }))} selected={campaignIds} onChange={setCampaignIds} placeholder="All campaigns" />
    <button type="button" className="secondary clearBtn" disabled={!active} title="Clear filters" onClick={() => { setCampaignIds([]); setFromDate(''); setToDate('') }}>Clear</button>
    <button type="button" className="secondary" disabled={loading} onClick={() => setReload(n => n + 1)}><RefreshCw size={14} /> Refresh</button>
    <button type="button" className="secondary" disabled={!report?.leads} onClick={() => report && exportCsv(report, brand)}><Download size={14} /> Export</button>
  </div>

  const head = <div className="panelHead"><div><h2>Outreach report</h2><p>Email and contact form outcomes across {brandLabel(brand)} LinkedIn campaigns</p></div>{filters}</div>

  if (!report) {
    return <section className="panel reportPanel">{head}
      {error ? <div className="empty compact"><h3>Could not load the report</h3><p>{error}</p><button type="button" className="secondary" onClick={() => setReload(n => n + 1)}>Try again</button></div> : <div className="empty compact"><p>Loading LinkedIn report…</p></div>}
    </section>
  }

  const cards = [
    { label: 'Leads', value: report.leads, note: `Across ${report.campaigns} campaign${report.campaigns === 1 ? '' : 's'}`, icon: <Users size={14} /> },
    { label: 'Leads reached', value: report.reached, note: `${report.reach_rate}% by form or email`, icon: <Target size={14} /> },
    { label: 'Forms filled', value: report.forms_filled, note: `${report.form_rate}% of leads`, icon: <FileCheck2 size={14} /> },
    { label: 'Leads emailed', value: report.emails_sent, note: `${report.total_emails} emails · ${report.sequences_active} active`, icon: <Mail size={14} /> },
    { label: 'Bounced', value: report.bounced, note: `${report.bounce_rate}% of emailed leads`, icon: <MailX size={14} /> },
  ]
  const sources = { ...report.source_chart, statuses: report.source_chart.statuses.map(s => ({ ...s, label: s.status === 'unknown' ? 'Unknown' : emailSourceLabel(s.status) })) }
  const peak = Math.max(1, ...report.trend.flatMap(d => TREND.map(t => d[t.key])))
  const dense = report.trend.length > 7
  const labelEvery = Math.ceil(report.trend.length / 5)

  return <div className="linkedinReport">
    {error && <div className="error">{error}</div>}
    <section className="stats five">
      {cards.map(card => <div className="stat" key={card.label}>
        <span>{card.label}</span><strong>{card.value}</strong><small>{card.icon} {card.note}</small>
      </div>)}
    </section>
    <section className="panel reportPanel reportHead">{head}</section>
    <div className="reportGrid">
      <ChartPanel title="Email delivery" note="Email outcome for each lead" chart={report.email_chart} />
      <ChartPanel title="Email engagement" note="What happened to tracked emails" chart={report.engagement_chart} totalLabel="Tracked leads" />
    </div>
    <div className="reportGrid">
      <ChartPanel title="Contact form delivery" note="Contact form outcome for each lead" chart={report.form_chart} />
      <ChartPanel title="Contact form engagement" note="Profile link clicks from tracked forms" chart={report.form_engagement_chart || { total: 0, statuses: [] }} totalLabel="Tracked forms" />
    </div>
    <div className="reportGrid three">
      <ChartPanel title="Lead relevance" note="How your team marked these leads" chart={report.relevance_chart} />
      <section className="panel reportPanel">
        <div className="panelHead"><div><h2>Email funnel</h2><p>From collected lead to profile click</p></div></div>
        <div className="reportFunnel">
          {report.funnel.map(step => <div key={step.label}>
            <span>{step.label}</span>
            <div className="funnelBar"><i style={{ width: `${report.leads ? (step.count / report.leads) * 100 : 0}%` }} /></div>
            <b>{step.count}</b>
          </div>)}
        </div>
      </section>
      <section className="panel reportPanel">
        <div className="panelHead"><div><h2>Daily activity</h2><p>Up to the last 30 days of activity</p></div></div>
        {report.trend.length ? <>
          <div className="trendLegend">{TREND.map(t => <span key={t.key}><i className="legendSwatch" style={{ background: t.color }} />{t.label}</span>)}</div>
          <div className={`reportTrend ${dense ? 'dense' : ''}`}>
            {report.trend.map((day, index) => {
              const label = new Date(`${day.date}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
              return <div key={day.date} className="trendDay" title={`${label}: ${TREND.map(t => `${day[t.key]} ${t.label.toLowerCase()}`).join(', ')}`}>
                <div className="trendBars">{TREND.map(t => <div key={t.key} style={{ height: `${(day[t.key] / peak) * 100}%`, background: t.color }}>{report.trend.length <= 7 && day[t.key] > 0 && <small>{day[t.key]}</small>}</div>)}</div>
                <span>{!dense || index % labelEvery === 0 ? label : '\u00a0'}</span>
              </div>
            })}
          </div>
        </> : <div className="empty compact"><p>No activity for these filters.</p></div>}
      </section>
    </div>
    <div className="reportGrid">
      <ChartPanel title="Bounce reasons" note="Why emails were not delivered" chart={report.bounce_chart} totalLabel="Bounced leads" />
      <ChartPanel title="Email sources" note="Where the emailed addresses were found" chart={sources} totalLabel="Emailed leads" />
    </div>
  </div>
}
