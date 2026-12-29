import { useMemo, useState } from 'react'
import { CalendarClock, LoaderCircle, Plus } from 'lucide-react'
import { formatHour, parseProfileList, type LinkedInCampaignPayload, type LinkedInConfig } from '../../services/linkedinService'

export default function LinkedInCampaignForm({
  config,
  loading,
  error,
  onClose,
  onSubmit,
}: {
  config: LinkedInConfig | null
  loading: boolean
  error: string
  onClose: () => void
  onSubmit: (payload: LinkedInCampaignPayload) => Promise<void>
}) {
  const [name, setName] = useState('')
  const [profiles, setProfiles] = useState('')
  const [enrich, setEnrich] = useState(true)
  const [localError, setLocalError] = useState('')
  const maxProfiles = config?.max_profiles || 100
  const { urls, invalid } = useMemo(() => parseProfileList(profiles), [profiles])

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (name.trim().length < 2) {
      setLocalError('Campaign name is required.')
      return
    }
    if (invalid.length) {
      setLocalError(`Invalid LinkedIn profile URL: ${invalid[0]}${invalid.length > 1 ? ` (and ${invalid.length - 1} more)` : ''}`)
      return
    }
    if (!urls.length) {
      setLocalError('Add at least one LinkedIn profile URL.')
      return
    }
    if (urls.length > maxProfiles) {
      setLocalError(`A campaign can include up to ${maxProfiles} LinkedIn profiles.`)
      return
    }
    setLocalError('')
    await onSubmit({
      name: name.trim(),
      target_profile_urls: urls,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || '',
      enrich_contacts: enrich,
    })
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <form className="modal" onSubmit={submit}>
      <div className="modalHead"><div><span className="eyebrow">LINKEDIN LEADS</span><h2>Create LinkedIn campaign</h2></div><button type="button" className="close" onClick={onClose}>×</button></div>
      <p className="sub">Collect comments written by these profiles on other people’s posts. LinkedIn login credentials are not required. Every user can see this campaign and its leads.</p>
      <label>Campaign name<input required minLength={2} maxLength={100} value={name} onChange={e => setName(e.target.value)} placeholder="Founder comment research" /></label>
      <label>LinkedIn Profile URLs
        <textarea
          required
          className="profileListField"
          value={profiles}
          onChange={e => setProfiles(e.target.value)}
          placeholder={'https://www.linkedin.com/in/username/\nhttps://www.linkedin.com/in/another-user/'}
        />
        <small className="sub formHint">
          One profile per line · {urls.length} of {maxProfiles} profiles
          {invalid.length > 0 && <span className="errorText"> · {invalid.length} invalid</span>}
        </small>
      </label>
      <div className="scheduleNote">
        <CalendarClock size={16} />
        <span>Runs daily at <b>{formatHour(config?.daily_run_hour)}</b> and collects comments from the last 24 hours.</span>
      </div>
      <label className="checkline"><input type="checkbox" checked={enrich} onChange={e => setEnrich(e.target.checked)} /> Enrich original post authors with publicly available business contact details</label>
      {(localError || error) && <div className="error">{localError || error}</div>}
      <button className="primary full" disabled={loading}>{loading ? <LoaderCircle className="spin" size={17} /> : <Plus size={17} />} {loading ? 'Creating campaign' : 'Create campaign'}</button>
    </form>
  </div>
}
