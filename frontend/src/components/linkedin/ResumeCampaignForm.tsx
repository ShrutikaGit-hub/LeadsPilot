import { useEffect, useState } from 'react'
import { LoaderCircle, Play, ShieldCheck } from 'lucide-react'
import type { LinkedInCampaign, LinkedInConfig } from '../../services/linkedinService'

export type ResumeCampaignPayload = {
  form_fill_enabled: boolean
  authorized_outreach: boolean
  email_fallback_enabled: boolean
  authorized_email_outreach: boolean
  email_follow_up_days?: number[]
  sender_name?: string
  sender_email?: string
  sender_phone?: string
  sender_company?: string
  sender_website?: string
  message_subject?: string
  message_template?: string
  ai_prompt?: string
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
  const [followUpDays, setFollowUpDays] = useState((campaign.email_follow_up_days || config?.email_follow_up_days || [2, 2, 1]).join(', '))
  const [senderName, setSenderName] = useState(campaign.sender_name || '')
  const [senderEmail, setSenderEmail] = useState(campaign.sender_email || '')
  const [senderPhone, setSenderPhone] = useState(campaign.sender_phone || '')
  const [senderCompany, setSenderCompany] = useState(campaign.sender_company || '')
  const [senderWebsite, setSenderWebsite] = useState(campaign.sender_website || '')
  const [subject, setSubject] = useState(campaign.message_subject || 'Business enquiry')
  const [template, setTemplate] = useState(campaign.message_template || '')
  const [aiPrompt, setAiPrompt] = useState(campaign.ai_prompt || config?.default_ai_prompt || '')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const needsDetails = formFill || emailOutreach

  useEffect(() => {
    if (!aiPrompt && config?.default_ai_prompt) setAiPrompt(config.default_ai_prompt)
  }, [aiPrompt, config?.default_ai_prompt])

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
    if (formFill) {
      if (![senderName, senderEmail, senderPhone, senderCompany, senderWebsite, subject].every(v => v.trim())) {
        setError('Sender name, email, phone, company, website, and message subject are required for form filling.')
        return
      }
      if (!senderEmail.includes('@')) {
        setError('Enter a valid sender email address.')
        return
      }
    }
    if (emailOutreach) {
      if (!config?.smtp_configured) {
        setError('Configure SMTP_HOST and SMTP_FROM in backend/.env to send outreach emails.')
        return
      }
      if (![senderName, senderEmail, senderCompany, subject].every(v => v.trim())) {
        setError('Sender name, email, company, and message subject are required to email leads.')
        return
      }
      if (!senderEmail.includes('@')) {
        setError('Enter a valid sender email address.')
        return
      }
    }
    if (needsDetails && !config?.gemini_configured && !template.trim()) {
      setError('Configure GEMINI_API_KEY or provide a fallback message template.')
      return
    }
    const followUps = followUpDays.split(/[,;\s]+/).map(part => part.trim()).filter(Boolean).map(part => Number(part))
    if (emailOutreach && followUps.some(day => !Number.isInteger(day) || day < 0)) {
      setError('Follow-up sequence must be whole days, for example 2, 2, 1 or 1 3 7.')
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
        email_follow_up_days: emailOutreach ? followUps : [],
        sender_name: senderName.trim(),
        sender_email: senderEmail.trim(),
        sender_phone: senderPhone.trim(),
        sender_company: senderCompany.trim(),
        sender_website: senderWebsite.trim(),
        message_subject: subject.trim() || 'Business enquiry',
        message_template: template,
        ai_prompt: aiPrompt.trim() || config?.default_ai_prompt || '',
      })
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
      <p className="sub">Choose each permission separately. Form filling and email outreach can be enabled independently. If this campaign has never filled forms or sent email, add those details here.</p>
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
        {emailOutreach && <label className="followUpField">Follow-up sequence (days)
          <input value={followUpDays} onChange={e => setFollowUpDays(e.target.value)} placeholder="2, 2, 1" />
          <small className="muted">First email is sent immediately, then follow-ups wait these days. Leave empty to send only the first email.</small>
        </label>}
        {needsDetails && <>
          <label>Your name<input required value={senderName} onChange={e => setSenderName(e.target.value)} placeholder="Your name" /></label>
          <label>Your email<input required type="email" value={senderEmail} onChange={e => setSenderEmail(e.target.value)} placeholder="you@company.com" /></label>
          <div className="two">
            <label>Phone<input required={formFill} value={senderPhone} onChange={e => setSenderPhone(e.target.value)} placeholder="+91..." /></label>
            <label>Company<input required value={senderCompany} onChange={e => setSenderCompany(e.target.value)} placeholder="Your company" /></label>
          </div>
          <label>Website<input required={formFill} type="url" value={senderWebsite} onChange={e => setSenderWebsite(e.target.value)} placeholder="https://..." /></label>
          <label>Message subject<input required value={subject} onChange={e => setSubject(e.target.value)} /></label>
          <label>AI prompt for form and email messages
            <textarea className="aiPromptField" rows={8} value={aiPrompt} onChange={e => setAiPrompt(e.target.value)} placeholder="Loading default LinkedIn prompt…" />
          </label>
          <label>Fallback message template<textarea rows={3} value={template} onChange={e => setTemplate(e.target.value)} placeholder="Optional — used only if Gemini is unavailable" /></label>
        </>}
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
