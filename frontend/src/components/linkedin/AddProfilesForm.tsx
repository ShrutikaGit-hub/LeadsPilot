import { useMemo, useState } from 'react'
import { LoaderCircle, Pencil, Trash2 } from 'lucide-react'
import { formatHour, parseProfileList, profileSlug, type LinkedInCampaign } from '../../services/linkedinService'

export default function AddProfilesForm({
  campaign,
  maxProfiles,
  onClose,
  onSubmit,
}: {
  campaign: LinkedInCampaign
  maxProfiles: number
  onClose: () => void
  onSubmit: (urls: string[]) => Promise<void>
}) {
  const current = campaign.target_profile_urls?.length ? campaign.target_profile_urls : [campaign.target_profile_url].filter(Boolean)
  const [kept, setKept] = useState(current)
  const [profiles, setProfiles] = useState('')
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
    if (invalid.length) return setError(`Invalid LinkedIn profile URL: ${invalid[0]}${invalid.length > 1 ? ` (and ${invalid.length - 1} more)` : ''}`)
    if (!kept.length && !fresh.length) return setError('Keep at least one LinkedIn profile in this campaign.')
    if (nextCount > maxProfiles) return setError(`A campaign can include up to ${maxProfiles} profiles.`)
    setSaving(true)
    setError('')
    try {
      await onSubmit([...kept, ...fresh])
      onClose()
    } catch (err: any) {
      setError(err.message || 'Could not update profiles')
    } finally {
      setSaving(false)
    }
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget && !saving) onClose() }}>
    <form className="modal" onSubmit={submit}>
      <div className="modalHead"><div><span className="eyebrow">LINKEDIN LEADS</span><h2>Edit profiles</h2></div><button type="button" className="close" onClick={onClose} disabled={saving}>×</button></div>
      <p className="sub">{campaign.name} currently has {current.length} profile{current.length === 1 ? '' : 's'}. Add or remove profiles; changes apply from the next run{campaign.schedule_enabled ? ` (daily at ${formatHour(campaign.schedule_hour)})` : ''}.</p>
      <div className="editProfileList">
        {kept.map(url => (
          <div className="editProfileRow" key={url}>
            <a href={url} target="_blank" rel="noreferrer" title={url}>{profileSlug(url) || url}</a>
            <button type="button" className="fancyBtn delete" disabled={saving || kept.length + fresh.length <= 1} onClick={() => { setKept(items => items.filter(item => item !== url)); setError('') }}>
              <Trash2 size={13} /> Remove
            </button>
          </div>
        ))}
        {!kept.length && <p className="sub">All current profiles were removed. Add at least one profile before saving.</p>}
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
      {error && <div className="error">{error}</div>}
      <button className="primary full" disabled={saving || nextCount === 0}>{saving ? <LoaderCircle className="spin" size={17} /> : <Pencil size={17} />} {saving ? 'Saving profiles' : 'Save profiles'}</button>
    </form>
  </div>
}
