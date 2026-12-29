import { useMemo, useState } from 'react'
import { LoaderCircle, UserPlus } from 'lucide-react'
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
  const [profiles, setProfiles] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const current = campaign.target_profile_urls || []
  const remaining = Math.max(0, maxProfiles - current.length)
  const { urls, invalid } = useMemo(() => parseProfileList(profiles), [profiles])
  const existing = useMemo(() => new Set(current.map(url => profileSlug(url).toLowerCase())), [current])
  const fresh = urls.filter(entry => {
    const url = new URL(entry.startsWith('http') ? entry : `https://${entry}`)
    return !existing.has(profileSlug(url.pathname).toLowerCase())
  })
  const duplicates = urls.length - fresh.length

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (invalid.length) return setError(`Invalid LinkedIn profile URL: ${invalid[0]}${invalid.length > 1 ? ` (and ${invalid.length - 1} more)` : ''}`)
    if (!fresh.length) return setError(duplicates ? 'These profiles are already in this campaign.' : 'Add at least one LinkedIn profile URL.')
    if (fresh.length > remaining) return setError(`You can add up to ${remaining} more profile${remaining === 1 ? '' : 's'}.`)
    setSaving(true)
    setError('')
    try {
      await onSubmit(fresh)
      onClose()
    } catch (err: any) {
      setError(err.message || 'Could not add profiles')
    } finally {
      setSaving(false)
    }
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget && !saving) onClose() }}>
    <form className="modal" onSubmit={submit}>
      <div className="modalHead"><div><span className="eyebrow">LINKEDIN LEADS</span><h2>Add profiles</h2></div><button type="button" className="close" onClick={onClose} disabled={saving}>×</button></div>
      <p className="sub">{campaign.name} currently has {current.length} profile{current.length === 1 ? '' : 's'}. New profiles are included from the next run{campaign.schedule_enabled ? ` (daily at ${formatHour(campaign.schedule_hour)})` : ''}.</p>
      <label>LinkedIn Profile URLs
        <textarea
          required
          autoFocus
          className="profileListField"
          value={profiles}
          onChange={e => { setProfiles(e.target.value); setError('') }}
          placeholder={'https://www.linkedin.com/in/username/\nhttps://www.linkedin.com/in/another-user/'}
        />
        <small className="sub formHint">
          One profile per line · {fresh.length} of {remaining} available
          {duplicates > 0 && ` · ${duplicates} already added`}
          {invalid.length > 0 && <span className="errorText"> · {invalid.length} invalid</span>}
        </small>
      </label>
      {error && <div className="error">{error}</div>}
      <button className="primary full" disabled={saving || remaining === 0}>{saving ? <LoaderCircle className="spin" size={17} /> : <UserPlus size={17} />} {saving ? 'Adding profiles' : 'Add profiles'}</button>
    </form>
  </div>
}
