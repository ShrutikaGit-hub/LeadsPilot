import { useEffect, useMemo, useState } from 'react'
import { CalendarClock, LoaderCircle, Plus, ShieldCheck } from 'lucide-react'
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
  const [formFill, setFormFill] = useState(true)
  const [authorized, setAuthorized] = useState(false)
  const [emailOutreach, setEmailOutreach] = useState(false)
  const [authorizedEmail, setAuthorizedEmail] = useState(false)
  const [followUpDays, setFollowUpDays] = useState((config?.email_follow_up_days || [2, 2, 1]).join(', '))
  const [senderName, setSenderName] = useState('')
  const [senderEmail, setSenderEmail] = useState('')
  const [senderPhone, setSenderPhone] = useState('')
  const [senderCompany, setSenderCompany] = useState('')
  const [senderWebsite, setSenderWebsite] = useState('')
  const [subject, setSubject] = useState('Business enquiry')
  const [template, setTemplate] = useState('')
  const [aiPrompt, setAiPrompt] = useState(config?.default_ai_prompt || '')
  const [localError, setLocalError] = useState('')
  const maxProfiles = config?.max_profiles || 100
  const { urls, invalid } = useMemo(() => parseProfileList(profiles), [profiles])

  useEffect(() => {
    if (!aiPrompt && config?.default_ai_prompt) setAiPrompt(config.default_ai_prompt)
  }, [aiPrompt, config?.default_ai_prompt])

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
    const followUps = followUpDays.split(/[,;\s]+/).map(part => part.trim()).filter(Boolean).map(part => Number(part))
    if (formFill) {
      if (!authorized) {
        setLocalError('Confirm that you are authorized to contact these companies through their websites.')
        return
      }
      if (![senderName, senderEmail, senderPhone, senderCompany, senderWebsite, subject].every(v => v.trim())) {
        setLocalError('Sender name, email, phone, company, website, and message subject are required for form filling.')
        return
      }
      if (!senderEmail.includes('@')) {
        setLocalError('Enter a valid sender email address.')
        return
      }
      if (!config?.gemini_configured && !template.trim()) {
        setLocalError('Configure GEMINI_API_KEY or provide a fallback message template.')
        return
      }
    }
    if (emailOutreach) {
      if (!authorizedEmail) {
        setLocalError('Confirm that you are authorized to email these companies.')
        return
      }
      if (!config?.smtp_configured) {
        setLocalError('Configure SMTP_HOST and SMTP_FROM in backend/.env to send outreach emails.')
        return
      }
      if (![senderName, senderEmail, senderCompany, subject].every(v => v.trim())) {
        setLocalError('Sender name, email, company, and message subject are required to email leads.')
        return
      }
      if (!senderEmail.includes('@')) {
        setLocalError('Enter a valid sender email address.')
        return
      }
      if (!config?.gemini_configured && !template.trim()) {
        setLocalError('Configure GEMINI_API_KEY or provide a fallback message template.')
        return
      }
      if (followUps.some(day => !Number.isInteger(day) || day < 0)) {
        setLocalError('Follow-up sequence must be whole days, for example 2, 2, 1 or 1 3 7.')
        return
      }
    }
    setLocalError('')
    await onSubmit({
      name: name.trim(),
      target_profile_urls: urls,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || '',
      enrich_contacts: enrich,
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
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <form className="modal linkedInCampaignModal" onSubmit={submit}>
      <div className="modalHead"><div><span className="eyebrow">LINKEDIN LEADS</span><h2>Create LinkedIn campaign</h2></div><button type="button" className="close" onClick={onClose}>×</button></div>
      <p className="sub">Collect comments from these profiles. After leads are saved, you can fill website forms and email every lead. LinkedIn login is not required.</p>
      <label>Campaign name<input required minLength={2} maxLength={100} value={name} onChange={e => setName(e.target.value)} placeholder="Founder comment research" /></label>
      <label className="checkline"><input type="checkbox" checked={emailOutreach} onChange={e => { setEmailOutreach(e.target.checked); if (!e.target.checked) setAuthorizedEmail(false) }} /> Email every lead after the LinkedIn run</label>
      <label className="followUpField">Follow-up sequence (days)
        <input value={followUpDays} onChange={e => { setFollowUpDays(e.target.value); if (!emailOutreach) setEmailOutreach(true) }} placeholder="2, 2, 1" />
        <small className="muted">Used when emailing every lead. First email is sent immediately, then follow-ups wait these days. Any sequence is allowed, for example 2, 2, 1 or 1 3 7. Leave empty to send only the first email.</small>
      </label>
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
      <label className="checkline"><input type="checkbox" checked={formFill} onChange={e => setFormFill(e.target.checked)} /> After the LinkedIn run, fill contact forms on company websites</label>
      {(formFill || emailOutreach) && <div className="submissionFields">
        {formFill && <div className="note"><ShieldCheck size={16} /> Uses a website already stored on the lead when available. If the post names a different company than the profile, the post company is used. If no website is stored, AI looks it up from the post and company name. CAPTCHA and unsupported forms are skipped.</div>}
        {formFill && <label className="checkline"><input type="checkbox" checked={authorized} onChange={e => setAuthorized(e.target.checked)} required /> I confirm that I am authorized to contact these companies through their websites.</label>}
        <label>Your name<input required={formFill || emailOutreach} value={senderName} onChange={e => setSenderName(e.target.value)} placeholder="Your name" /></label>
        <label>Your email<input required={formFill || emailOutreach} type="email" value={senderEmail} onChange={e => setSenderEmail(e.target.value)} placeholder="you@company.com" /></label>
        <div className="two"><label>Phone<input required={formFill} value={senderPhone} onChange={e => setSenderPhone(e.target.value)} placeholder="+91..." /></label><label>Company<input required={formFill || emailOutreach} value={senderCompany} onChange={e => setSenderCompany(e.target.value)} placeholder="Your company" /></label></div>
        <label>Website<input required={formFill} type="url" value={senderWebsite} onChange={e => setSenderWebsite(e.target.value)} placeholder="https://..." /></label>
        <label>Message subject<input required={formFill || emailOutreach} value={subject} onChange={e => setSubject(e.target.value)} /></label>
        <label>AI prompt for form and email messages
          <textarea className="aiPromptField" rows={10} value={aiPrompt} onChange={e => setAiPrompt(e.target.value)} placeholder="Loading default LinkedIn prompt…" />
        </label>
        <label>Fallback message template<textarea rows={4} value={template} onChange={e => setTemplate(e.target.value)} placeholder="Optional — used only if Gemini is unavailable" /></label>
        <small className="muted">The AI message is personalized from the LinkedIn post content. Token: {'{{business_name}}'}.</small>
        {emailOutreach && <div className="note">
          <ShieldCheck size={16} />
          <span>Emails every lead. AI looks for a public email in the LinkedIn post and on the company website. Replies go to your sender email.</span>
        </div>}
        {emailOutreach && <label className="checkline"><input type="checkbox" checked={authorizedEmail} onChange={e => setAuthorizedEmail(e.target.checked)} required /> I confirm that I am authorized to email these companies.</label>}
        {emailOutreach && !config?.smtp_configured && <small className="errorText">SMTP is not configured. Add SMTP_HOST and SMTP_FROM in backend/.env before creating this campaign.</small>}
      </div>}
      {(localError || error) && <div className="error">{localError || error}</div>}
      <button className="primary full" disabled={loading}>{loading ? <LoaderCircle className="spin" size={17} /> : <Plus size={17} />} {loading ? 'Creating campaign' : 'Create campaign'}</button>
    </form>
  </div>
}
