import { useEffect, useState } from 'react'
import { Check, ExternalLink, FilterX, RefreshCw, Search, UserRound } from 'lucide-react'
import { linkedinService, type LinkedInLead, type LinkedInLeadPage } from '../../services/linkedinService'
import { ExpandableText, OtherInfo, type InfoLink } from '../LeadCells'

const PAGE_SIZE = 50

function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}

export default function NoiseLeads({ token, campaignId = '', brand = '', showCampaign = false, onReleased }: {
  token: string; campaignId?: string; brand?: string; showCampaign?: boolean; onReleased: () => void
}) {
  const [data, setData] = useState<LinkedInLeadPage | null>(null)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [reload, setReload] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState('')

  useEffect(() => {
    let cancelled = false
    const params = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) })
    if (campaignId) params.set('campaign_id', campaignId)
    if (brand) params.set('brand', brand)
    if (search.trim()) params.set('q', search.trim())
    setLoading(true)
    linkedinService.noise(token, params)
      .then(result => {
        if (cancelled) return
        if (!result.items.length && page > 1) { setPage(page - 1); return }
        setData(result); setError('')
      })
      .catch((err: any) => { if (!cancelled) setError(err.message || 'Could not load noise') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token, campaignId, brand, page, search, reload])

  async function release(lead: LinkedInLead) {
    const outreach = lead.release_outreach ? ` LeadPilot will then ${lead.release_outreach}.` : ''
    if (!window.confirm(`Mark this post by ${lead.name || 'this author'} as relevant and process it?${outreach}`)) return
    setBusy(lead.id); setNotice(''); setError('')
    try {
      const result = await linkedinService.releaseLead(token, lead.id)
      setData(current => current && { ...current, total: Math.max(0, current.total - 1), items: current.items.filter(i => i.id !== lead.id) })
      setNotice(`${lead.name || 'Lead'}: ${result.message}`)
      setReload(n => n + 1)
      onReleased()
    } catch (err: any) {
      setError(err.message || 'Could not process this lead')
    } finally {
      setBusy('')
    }
  }

  const total = data?.total || 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  return <div>
    <p className="trackingNote">Hiring posts are set aside here and are not enriched, categorized, or contacted. Mark one Relevant to process it as a normal lead.</p>
    <div className="filterRow">
      <label className="inlineField searchField"><Search size={14} />
        <input type="search" value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} placeholder="Search name or post content" aria-label="Noise search" />
      </label>
      <button type="button" className="secondary" disabled={loading} onClick={() => setReload(n => n + 1)}><RefreshCw size={14} /> Refresh</button>
      <small className="filterCount">{total} post{total === 1 ? '' : 's'}</small>
    </div>
    {notice && <p className="trackingNote" role="status">{notice}</p>}
    {error && <p className="trackingNote errorText" role="alert">{error}</p>}
    {!data
      ? !error && <div className="empty compact"><p>Loading noise…</p></div>
      : !data.items.length
        ? <div className="empty compact">
          {search.trim()
            ? <><Search size={24} /><h3>No matching posts</h3><p>Try a different search.</p></>
            : <><FilterX size={24} /><h3>No noise</h3><p>Hiring posts found in new campaign runs will appear here.</p></>}
        </div>
        : <div className="tableWrap">
          <table className="leadsTable trackingTable noiseTable">
            <thead><tr><th>DATE</th>{showCampaign && <th>CAMPAIGN</th>}<th>NAME</th><th>POST CONTENT</th><th>MATCHED KEYWORDS</th><th>LINKS</th><th>RELEVANCE</th></tr></thead>
            <tbody>
              {data.items.map(lead => {
                const links: InfoLink[] = []
                if (lead.linkedin_profile) links.push({ key: 'profile', href: lead.linkedin_profile, label: 'Profile', icon: <UserRound size={13} />, external: true })
                if (lead.original_post_url) links.push({ key: 'post', href: lead.original_post_url, label: 'Open post', icon: <ExternalLink size={13} />, external: true })
                const headline = lead.job_title || lead.lead?.headline || lead.post?.author_headline
                return <tr key={lead.id}>
                  <td>{formatDate(lead.crawl_date || lead.created_at)}</td>
                  {showCampaign && <td>{lead.campaign_name || '—'}</td>}
                  <td><b>{lead.name || '—'}</b>{headline && <small className="trackingSub">{headline}</small>}</td>
                  <td><ExpandableText content={lead.post_content} lines={4} className="noisePost" /></td>
                  <td><div className="noiseKeywords">{(lead.noise_keywords || []).map(k => <span key={k}>{k}</span>)}</div></td>
                  <td><OtherInfo links={links} /></td>
                  <td><div className="relevanceCell">
                    <button type="button" className="relevanceBtn yes" disabled={busy === lead.id} title="Process this lead" onClick={() => release(lead)}>
                      <Check size={13} /> {busy === lead.id ? 'Queuing…' : 'Relevant'}
                    </button>
                  </div></td>
                </tr>
              })}
            </tbody>
          </table>
        </div>}
    {pages > 1 && <div className="paginationBar">
      <button type="button" className="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
      <small>Page {page} of {pages}</small>
      <button type="button" className="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
  </div>
}
