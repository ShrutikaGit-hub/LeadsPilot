import { useEffect } from 'react'
import type { LinkedInCampaign, LinkedInConfig, LinkedInOutreachPayload } from '../../services/linkedinService'

export type OutreachValues = {
  formFill: boolean
  emailOutreach: boolean
  followUpDays: string
  senderName: string
  senderEmail: string
  senderPhone: string
  senderCompany: string
  senderWebsite: string
  subject: string
  template: string
  aiPrompt: string
  emailAiPrompt: string
}

export function outreachDefaults(config: LinkedInConfig | null, campaign?: LinkedInCampaign): OutreachValues {
  const savedDays = campaign && (campaign.email_fallback_enabled || campaign.email_follow_up_days?.length)
    ? campaign.email_follow_up_days
    : undefined
  return {
    formFill: campaign ? Boolean(campaign.form_fill_enabled) : true,
    emailOutreach: Boolean(campaign?.email_fallback_enabled),
    followUpDays: (savedDays || config?.email_follow_up_days || [2, 2, 1]).join(', '),
    senderName: campaign?.sender_name || '',
    senderEmail: campaign?.sender_email || '',
    senderPhone: campaign?.sender_phone || '',
    senderCompany: campaign?.sender_company || '',
    senderWebsite: campaign?.sender_website || '',
    subject: campaign?.message_subject || 'Business enquiry',
    template: campaign?.message_template || '',
    aiPrompt: campaign?.ai_prompt || config?.default_ai_prompt || '',
    emailAiPrompt: campaign?.email_ai_prompt || config?.default_email_ai_prompt || '',
  }
}

function followUpList(value: string) {
  return value.split(/[,;\s]+/).filter(Boolean).map(Number)
}

export function outreachError(values: OutreachValues, config: LinkedInConfig | null) {
  const { formFill, emailOutreach, senderName, senderEmail, senderPhone, senderCompany, senderWebsite, subject } = values
  if (!formFill && !emailOutreach) return ''
  if (formFill && ![senderName, senderEmail, senderPhone, senderCompany, senderWebsite, subject].every(v => v.trim())) {
    return 'Sender name, email, phone, company, website, and message subject are required for form filling.'
  }
  if (emailOutreach && !config?.smtp_configured) return 'Configure SMTP_HOST and SMTP_FROM in backend/.env to send outreach emails.'
  if (emailOutreach && ![senderName, senderEmail, senderCompany, subject].every(v => v.trim())) {
    return 'Sender name, email, company, and message subject are required to email leads.'
  }
  if (!senderEmail.includes('@')) return 'Enter a valid sender email address.'
  if (!config?.gemini_configured && !values.template.trim()) return 'Configure GEMINI_API_KEY or provide a fallback message template.'
  if (emailOutreach && followUpList(values.followUpDays).some(day => !Number.isInteger(day) || day < 0)) {
    return 'Follow-up sequence must be whole days, for example 2, 2, 1 or 1 3 7.'
  }
  return ''
}

export function outreachPayload(values: OutreachValues, config: LinkedInConfig | null): LinkedInOutreachPayload {
  return {
    form_fill_enabled: values.formFill,
    // Each switch states that turning it on confirms authorization.
    authorized_outreach: values.formFill,
    email_fallback_enabled: values.emailOutreach,
    authorized_email_outreach: values.emailOutreach,
    email_follow_up_days: values.emailOutreach ? followUpList(values.followUpDays) : [],
    sender_name: values.senderName.trim(),
    sender_email: values.senderEmail.trim(),
    sender_phone: values.senderPhone.trim(),
    sender_company: values.senderCompany.trim(),
    sender_website: values.senderWebsite.trim(),
    message_subject: values.subject.trim() || 'Business enquiry',
    message_template: values.template,
    ai_prompt: values.aiPrompt.trim() || config?.default_ai_prompt || '',
    email_ai_prompt: values.emailAiPrompt.trim() || config?.default_email_ai_prompt || '',
  }
}

export function ToggleRow({ checked, onChange, label, hint }: {
  checked: boolean
  onChange: (value: boolean) => void
  label: string
  hint?: string
}) {
  return <button type="button" role="switch" aria-checked={checked} className={`toggleRow ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)}>
    <span className="toggleText"><b>{label}</b>{hint && <small>{hint}</small>}</span>
    <span className="toggleTrack" aria-hidden="true"><span /></span>
  </button>
}

export default function OutreachFields({ values, onChange, config }: {
  values: OutreachValues
  onChange: (patch: Partial<OutreachValues>) => void
  config: LinkedInConfig | null
}) {
  const { formFill, emailOutreach } = values

  useEffect(() => {
    if (!values.aiPrompt && config?.default_ai_prompt) onChange({ aiPrompt: config.default_ai_prompt })
  }, [values.aiPrompt, config?.default_ai_prompt])

  useEffect(() => {
    if (!values.emailAiPrompt && config?.default_email_ai_prompt) onChange({ emailAiPrompt: config.default_email_ai_prompt })
  }, [values.emailAiPrompt, config?.default_email_ai_prompt])

  return <>
    <ToggleRow
      checked={formFill}
      onChange={value => onChange({ formFill: value })}
      label="Fill contact forms on company websites"
      hint="Turning this on confirms you are authorized to contact these companies through their websites. CAPTCHA and unsupported forms are skipped."
    />
    <ToggleRow
      checked={emailOutreach}
      onChange={value => onChange({ emailOutreach: value })}
      label="Email every lead"
      hint="Turning this on confirms you are authorized to email these companies. Replies go to your sender email."
    />
    {emailOutreach && !config?.smtp_configured && <small className="errorText">SMTP is not configured. Add SMTP_HOST and SMTP_FROM in backend/.env before sending emails.</small>}
    <label className="followUpField">Follow-up sequence (days)
      <input value={values.followUpDays} disabled={!emailOutreach} onChange={e => onChange({ followUpDays: e.target.value })} placeholder="2, 2, 1" />
      <small className="muted">{emailOutreach
        ? 'The first email is sent immediately, then each follow-up waits this many days, for example 2, 2, 1 or 1 3 7. Leave empty to send only the first email.'
        : 'Turn on Email every lead to set the follow-up sequence.'}</small>
    </label>
    {(formFill || emailOutreach) && <div className="submissionFields">
      <label>Your name<input required value={values.senderName} onChange={e => onChange({ senderName: e.target.value })} placeholder="Your name" /></label>
      <label>Your email<input required type="email" value={values.senderEmail} onChange={e => onChange({ senderEmail: e.target.value })} placeholder="you@company.com" /></label>
      <div className="two">
        <label>Phone<input required={formFill} value={values.senderPhone} onChange={e => onChange({ senderPhone: e.target.value })} placeholder="+91..." /></label>
        <label>Company<input required value={values.senderCompany} onChange={e => onChange({ senderCompany: e.target.value })} placeholder="Your company" /></label>
      </div>
      <label>Website<input required={formFill} type="url" value={values.senderWebsite} onChange={e => onChange({ senderWebsite: e.target.value })} placeholder="https://..." /></label>
      <label>Message subject<input required value={values.subject} onChange={e => onChange({ subject: e.target.value })} />
        {emailOutreach && <small className="muted">{formFill ? 'Used for contact forms. ' : ''}Emails get an AI-written subject and use this one only if the AI does not return a subject.</small>}
      </label>
      {formFill && <label>AI prompt for form filling
        <textarea className="aiPromptField" rows={8} value={values.aiPrompt} onChange={e => onChange({ aiPrompt: e.target.value })} placeholder="Loading default form prompt…" />
      </label>}
      {emailOutreach && <label>AI prompt for emails
        <textarea className="aiPromptField" rows={8} value={values.emailAiPrompt} onChange={e => onChange({ emailAiPrompt: e.target.value })} placeholder="Loading default email prompt…" />
        <small className="muted">Writes the subject and body of the first email. Follow-ups use it too, but stay shorter and keep the same subject.</small>
      </label>}
      <label>Fallback message template<textarea rows={3} value={values.template} onChange={e => onChange({ template: e.target.value })} placeholder="Optional — used only if Gemini is unavailable" /></label>
      <small className="muted">The AI message is personalized from the LinkedIn post content. Token: {'{{business_name}}'}.</small>
    </div>}
  </>
}
