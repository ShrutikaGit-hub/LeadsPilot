import { useState } from 'react'
import { LoaderCircle, Play, ShieldCheck } from 'lucide-react'
import type { LinkedInCampaign, LinkedInConfig } from '../../services/linkedinService'

export type ResumeCampaignPayload = {
  form_fill_enabled: boolean
  authorized_outreach: boolean
  email_fallback_enabled: boolean
  authorized_email_outreach: boolean
}

export default function ResumeCampaignForm({
  campaign,
  config,
  onClose,
  onSubmit,
}: {
  campaign: LinkedInCampaign
  config: LinkedInConfig | null
  onClose: () => void
  onSubmit: (payload: ResumeCampaignPayload) => Promise<void>
}) {
  const [formFill, setFormFill] = useState(Boolean(campaign.form_fill_enabled))
  const [authorized, setAuthorized] = useState(false)
  const [emailOutreach, setEmailOutreach] = useState(Boolean(campaign.email_fallback_enabled))
  const [authorizedEmail, setAuthorizedEmail] = useState(false)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (formFill && !authorized) {
      setError('Confirm that you are authorized to contact these companies through their websites.')
      return
    }
    if (emailOutreach && !authorizedEmail) {
      setError('Confirm that you are authorized to email these companies.')
      return
    }
    if (emailOutreach && !config?.smtp_configured) {
      setError('Configure SMTP_HOST and SMTP_FROM in backend/.env to send outreach emails.')
      return
    }
    setSaving(true)
    setError('')
    try {
      await onSubmit({
        form_fill_enabled: formFill,
        authorized_outreach: formFill && authorized,
        email_fallback_enabled: emailOutreach,
        authorized_email_outreach: emailOutreach && authorizedEmail,
      })
      onClose()
    } catch (err: any) {
      setError(err.message || 'Could not resume campaign')
    } finally {
      setSaving(false)
    }
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <form className="modal" onSubmit={submit}>
      <div className="modalHead">
        <div>
          <span className="eyebrow">LINKEDIN CAMPAIGN</span>
          <h2>Resume {campaign.name}</h2>
        </div>
        <button type="button" className="close" onClick={onClose}>×</button>
      </div>
      <p className="sub">Choose each permission separately. Form filling and email outreach can be enabled independently.</p>
      <div className="submissionFields">
        <label className="checkline">
          <input type="checkbox" checked={formFill} onChange={e => { setFormFill(e.target.checked); if (!e.target.checked) setAuthorized(false) }} />
          Fill contact forms on company websites
        </label>
        {formFill && <label className="checkline">
          <input type="checkbox" checked={authorized} onChange={e => setAuthorized(e.target.checked)} />
          I confirm that I am authorized to contact these companies through their websites.
        </label>}
        <label className="checkline">
          <input type="checkbox" checked={emailOutreach} onChange={e => { setEmailOutreach(e.target.checked); if (!e.target.checked) setAuthorizedEmail(false) }} />
          Email every lead
        </label>
        {emailOutreach && <label className="checkline">
          <input type="checkbox" checked={authorizedEmail} onChange={e => setAuthorizedEmail(e.target.checked)} />
          I confirm that I am authorized to email these companies.
        </label>}
        {emailOutreach && !config?.smtp_configured && <small className="errorText">SMTP is not configured. Add SMTP_HOST and SMTP_FROM in backend/.env before sending emails.</small>}
        <div className="note"><ShieldCheck size={16} /> Daily comment collection resumes after you confirm.</div>
      </div>
      {error && <div className="error">{error}</div>}
      <button className="fancyBtn run full" disabled={saving}>
        {saving ? <LoaderCircle className="spin" size={16} /> : <Play size={16} />} {saving ? 'Resuming' : 'Resume campaign'}
      </button>
    </form>
  </div>
}
