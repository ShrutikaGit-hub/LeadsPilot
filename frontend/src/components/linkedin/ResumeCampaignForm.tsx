import { useState } from 'react'
import { LoaderCircle, Play, ShieldCheck } from 'lucide-react'
import type { LinkedInCampaign, LinkedInConfig, LinkedInOutreachPayload } from '../../services/linkedinService'
import OutreachFields, { outreachDefaults, outreachError, outreachPayload } from './OutreachFields'

export default function ResumeCampaignForm({
  campaign,
  config,
  onClose,
  onSubmit,
}: {
  campaign: LinkedInCampaign
  config: LinkedInConfig | null
  onClose: () => void
  onSubmit: (payload: LinkedInOutreachPayload) => Promise<void>
}) {
  const [outreach, setOutreach] = useState(() => outreachDefaults(config, campaign))
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const starting = [outreach.formFill && 'form filling', outreach.emailOutreach && 'emails'].filter(Boolean).join(' and ')

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const problem = outreachError(outreach, config)
    if (problem) return setError(problem)
    setSaving(true)
    setError('')
    try {
      await onSubmit(outreachPayload(outreach, config))
      onClose()
    } catch (err: any) {
      setError(err.message || 'Could not resume campaign')
    } finally {
      setSaving(false)
    }
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <form className="modal linkedInCampaignModal" onSubmit={submit}>
      <div className="modalHead">
        <div>
          <span className="eyebrow">LINKEDIN CAMPAIGN</span>
          <h2>Resume {campaign.name}</h2>
        </div>
        <button type="button" className="close" onClick={onClose}>×</button>
      </div>
      <p className="sub">Choose each permission separately. Form filling and email outreach can be turned on independently.</p>
      <OutreachFields values={outreach} onChange={patch => setOutreach(current => ({ ...current, ...patch }))} config={config} />
      <div className="note"><ShieldCheck size={16} /> <span>Daily comment collection resumes.{starting && ` Pending ${starting} for existing leads start right away.`}</span></div>
      {error && <div className="error">{error}</div>}
      <button className="fancyBtn run full" disabled={saving}>
        {saving ? <LoaderCircle className="spin" size={16} /> : <Play size={16} />} {saving ? 'Resuming' : 'Resume campaign'}
      </button>
    </form>
  </div>
}
