import { ExternalLink, Globe2, Mail, Phone, UserRound } from 'lucide-react'
import { profileSlug, type LinkedInLead } from '../../services/linkedinService'
import { ExpandableText, OtherInfo, externalHref, hostLabel, type InfoLink } from '../LeadCells'

function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}

function text(value?: string | null) {
  return value && String(value).trim() ? value : '—'
}

export default function LinkedInLeadsTable({ leads, showCampaignMeta = false }: { leads: LinkedInLead[]; showCampaignMeta?: boolean }) {
  if (!leads.length) {
    return <div className="empty compact"><h3>No LinkedIn leads yet</h3><p>When a campaign completes, original post authors will appear here.</p></div>
  }
  const showCommenter = leads.some(lead => lead.daily_campaign)
  return <div className="tableWrap">
    <table className={`leadsTable ${showCampaignMeta || showCommenter ? 'withMeta' : ''}`}>
      <thead>
        <tr>
          {(showCampaignMeta || showCommenter) && <th>DATE</th>}
          {showCampaignMeta && <th>CAMPAIGN</th>}
          {showCommenter && <th>COMMENTED BY</th>}
          <th>NAME</th>
          <th>JOB TITLE</th>
          <th>COMPANY</th>
          <th>POST CONTENT</th>
          <th>OTHER INFORMATION</th>
          <th>ENRICHMENT STATUS</th>
        </tr>
      </thead>
      <tbody>
        {leads.map(lead => {
          const profile = lead.linkedin_profile || lead.lead?.linkedin_url || lead.post?.author_linkedin_url
          const postUrl = lead.original_post_url || lead.post?.url
          const website = lead.website || lead.enrichment?.company_website
          const email = lead.business_email || lead.enrichment?.business_email
          const phone = lead.enrichment?.business_phone
          const postContent = lead.post_content || lead.post?.content
          const status = lead.enrichment_status || lead.enrichment?.status || 'pending'
          const links: InfoLink[] = []
          if (profile) links.push({ key: 'profile', href: profile, label: 'Profile', icon: <UserRound size={13} />, external: true })
          if (postUrl) links.push({ key: 'post', href: postUrl, label: 'Open post', icon: <ExternalLink size={13} />, external: true })
          if (email) links.push({ key: 'email', href: `mailto:${email}`, label: email, icon: <Mail size={13} /> })
          if (phone) links.push({ key: 'phone', href: `tel:${phone}`, label: phone, icon: <Phone size={13} /> })
          if (website) links.push({ key: 'website', href: externalHref(website), label: hostLabel(website), title: website, icon: <Globe2 size={13} />, external: true })
          return <tr key={lead.id}>
            {(showCampaignMeta || showCommenter) && <td>{formatDate(showCampaignMeta ? lead.created_at : lead.comment_date || lead.created_at)}</td>}
            {showCampaignMeta && <td><b>{lead.campaign_name || '—'}</b></td>}
            {showCommenter && <td>{lead.target_profile?.url
              ? <a href={lead.target_profile.url} target="_blank" rel="noreferrer">{lead.target_profile.name || profileSlug(lead.target_profile.url)}</a>
              : text(lead.target_profile?.name)}</td>}
            <td><b>{text(lead.name || lead.lead?.name || lead.post?.author_name)}</b></td>
            <td>{text(lead.job_title || lead.lead?.job_title || lead.enrichment?.job_title)}</td>
            <td>{text(lead.company || lead.lead?.company || lead.enrichment?.company_name)}</td>
            <td><ExpandableText content={postContent} /></td>
            <td><OtherInfo links={links} limit={5} /></td>
            <td><span className={`pill ${status === 'enriched' ? 'completed' : 'queued'}`}>{status}</span></td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}
