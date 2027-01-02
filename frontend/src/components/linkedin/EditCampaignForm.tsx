import { useMemo, useState } from 'react'
import { CalendarClock, LoaderCircle, Pencil, Trash2 } from 'lucide-react'
import { brandLabel, campaignBrand, formatHour, parseProfileList, profileSlug, type LinkedInCampaign, type LinkedInCampaignEditPayload, type LinkedInConfig } from '../../services/linkedinService'
import OutreachFields, { outreachDefaults, outreachError, outreachPayload, ToggleRow } from './OutreachFields'

export default function EditCampaignForm({
  campaign,
  config,
  onClose,
  onSubmit,
}: {
  campaign: LinkedInCampaign
  config: LinkedInConfig | null
  onClose: () => void
  onSubmit: (payload: LinkedInCampaignEditPayload) => Promise<void>
}) {
  const maxProfiles = config?.max_profiles || 100
  const [name, setName] = useState(campaign.name)
  const [kept, setKept] = useState(() => campaign.target_profile_urls?.length ? campaign.target_profile_urls : [campaign.target_profile_url].filter(Boolean))
  const [profiles, setProfiles] = useState('')
  const [enrich, setEnrich] = useState(Boolean(campaign.enrich_contacts))
  const [outreach, setOutreach] = useState(() => outreachDefaults(config, campaign))
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const { urls, invalid } = useMemo(() => parseProfileList(profiles), [profiles])
  const existing = useMemo(() => new Set(kept.map(url => profileSlug(url).toLowerCase())), [kept])
  const fresh = urls.filter(entry => {
    const url = new URL(entry.startsWith('http') ? entry : `https://${entry}`)
    return !existing.has(profileSlug(url.pathname).toLowerCase())
  })
  const nextCount = kept.length + fresh.length

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (name.trim().length < 2) return setError('Campaign name is required.')
    if (invalid.length) return setError(`Invalid LinkedIn profile URL: ${invalid[0]}${invalid.length > 1 ? ` (and ${invalid.length - 1} more)` : ''}`)
    if (!nextCount) return setError('Keep at least one LinkedIn profile in this campaign.')
    if (nextCount > maxProfiles) return setError(`A campaign can include up to ${maxProfiles} profiles.`)
    const problem = outreachError(outreach, config)
    if (problem) return setError(problem)
    setSaving(true)
    setError('')
    try {
      await onSubmit({
        name: name.trim(),
        target_profile_urls: [...kept, ...fresh],
        enrich_contacts: enrich,
        ...outreachPayload(outreach, config),
      })
      onClose()
    } catch (err: any) {
      setError(err.message || 'Could not save the campaign')
    } finally {
      setSaving(false)
    }
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget && !saving) onClose() }}>
    <form className="modal linkedInCampaignModal" onSubmit={submit}>
      <div className="modalHead"><div><span className="eyebrow">{brandLabel(campaignBrand(campaign)).toUpperCase()} CAMPAIGN</span><h2>Edit campaign</h2></div><button type="button" className="close" onClick={onClose} disabled={saving}>×</button></div>
      <div className="scheduleNote">
        <CalendarClock size={16} />
        <span>Changes apply from the next run{campaign.schedule_enabled ? <> (daily at <b>{formatHour(campaign.schedule_hour)}</b>)</> : ', once this campaign is resumed'}. Leads already in an email sequence keep their current follow-up days.</span>
      </div>
      <label>Campaign name<input required minLength={2} maxLength={100} value={name} onChange={e => setName(e.target.value)} /></label>
      <label>LinkedIn profiles</label>
      <div className="editProfileList">
        {kept.map(url => (
          <div className="editProfileRow" key={url}>
            <a href={url} target="_blank" rel="noreferrer" title={url}>{profileSlug(url) || url}</a>
            <button type="button" className="fancyBtn delete" disabled={saving || nextCount <= 1} onClick={() => { setKept(items => items.filter(item => item !== url)); setError('') }}>
              <Trash2 size={13} /> Remove
            </button>
          </div>
        ))}
      </div>
      <label>Add LinkedIn Profile URLs
        <textarea
          className="profileListField"
          value={profiles}
          onChange={e => { setProfiles(e.target.value); setError('') }}
          placeholder={'https://www.linkedin.com/in/username/\nhttps://www.linkedin.com/in/another-user/'}
        />
        <small className="sub formHint">
          One profile per line · {nextCount} of {maxProfiles} profiles
          {invalid.length > 0 && <span className="errorText"> · {invalid.length} invalid</span>}
        </small>
      </label>
      <ToggleRow checked={enrich} onChange={setEnrich} label="Find business contact details" hint="Looks up publicly available details for the original post authors." />
      <OutreachFields values={outreach} onChange={patch => setOutreach(current => ({ ...current, ...patch }))} config={config} />
      {error && <div className="error">{error}</div>}
      <button className="primary full" disabled={saving}>{saving ? <LoaderCircle className="spin" size={17} /> : <Pencil size={17} />} {saving ? 'Saving campaign' : 'Save campaign'}</button>
    </form>
  </div>
}
