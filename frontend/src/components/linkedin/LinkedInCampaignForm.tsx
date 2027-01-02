import { useMemo, useState } from 'react'
import { CalendarClock, LoaderCircle, Plus } from 'lucide-react'
import { brandConfig, type BrandOption, type NewBrandPayload, brandLabel, formatHour, parseProfileList, type CampaignBrand, type LinkedInCampaignPayload, type LinkedInConfig } from '../../services/linkedinService'
import OutreachFields, { outreachDefaults, outreachError, outreachPayload, ToggleRow } from './OutreachFields'

const ADD_OTHER = '__add_other__'

export default function LinkedInCampaignForm({
  config: baseConfig,
  defaultBrand = 'socialchamps',
  brands,
  onAddBrand,
  loading,
  error,
  onClose,
  onSubmit,
}: {
  config: LinkedInConfig | null
  defaultBrand?: CampaignBrand
  brands: BrandOption[]
  onAddBrand: (payload: NewBrandPayload) => Promise<BrandOption>
  loading: boolean
  error: string
  onClose: () => void
  onSubmit: (payload: LinkedInCampaignPayload) => Promise<void>
}) {
  const [brand, setBrand] = useState<CampaignBrand>(defaultBrand)
  const config = useMemo(() => brandConfig(baseConfig, brand, brands), [baseConfig, brand, brands])
  const [drafts, setDrafts] = useState<Partial<Record<CampaignBrand, { aiPrompt: string; emailAiPrompt: string }>>>({})
  const [name, setName] = useState('')
  const [profiles, setProfiles] = useState('')
  const [enrich, setEnrich] = useState(true)
  const [outreach, setOutreach] = useState(() => outreachDefaults(config))
  const [localError, setLocalError] = useState('')
  const maxProfiles = config?.max_profiles || 100
  const { urls, invalid } = useMemo(() => parseProfileList(profiles), [profiles])

  // Each brand keeps its own prompts, so one brand's pitch is never sent for the other.
  const [newBrand, setNewBrand] = useState<NewBrandPayload | null>(null)
  const [addingBrand, setAddingBrand] = useState(false)
  const [brandError, setBrandError] = useState('')

  async function addBrand() {
    if (!newBrand || addingBrand) return
    if (newBrand.name.trim().length < 2) return setBrandError('Enter the brand name.')
    if (newBrand.website.trim().length < 4) return setBrandError('Enter the brand website.')
    if (newBrand.description.trim().length < 10) return setBrandError('Describe what this brand offers so the AI can write about it.')
    setAddingBrand(true)
    setBrandError('')
    try {
      const added = await onAddBrand(newBrand)
      changeBrand(added.id, [...brands, added])
      setNewBrand(null)
      setLocalError('')
    } catch (err: any) {
      setBrandError(err.message || 'Could not add this brand')
    } finally {
      setAddingBrand(false)
    }
  }

  // Enter adds the brand here and must not submit the campaign.
  const addOnEnter = (e: React.KeyboardEvent) => { if (e.key === 'Enter') { e.preventDefault(); addBrand() } }

  function changeBrand(next: CampaignBrand, options = brands) {
    const nextConfig = brandConfig(baseConfig, next, options)
    setDrafts(current => ({ ...current, [brand]: { aiPrompt: outreach.aiPrompt, emailAiPrompt: outreach.emailAiPrompt } }))
    setOutreach(current => ({
      ...current,
      aiPrompt: drafts[next]?.aiPrompt || nextConfig?.default_ai_prompt || '',
      emailAiPrompt: drafts[next]?.emailAiPrompt || nextConfig?.default_email_ai_prompt || '',
    }))
    setBrand(next)
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (newBrand) return setLocalError('Add the new brand or cancel it first.')
    if (name.trim().length < 2) return setLocalError('Campaign name is required.')
    if (invalid.length) return setLocalError(`Invalid LinkedIn profile URL: ${invalid[0]}${invalid.length > 1 ? ` (and ${invalid.length - 1} more)` : ''}`)
    if (!urls.length) return setLocalError('Add at least one LinkedIn profile URL.')
    if (urls.length > maxProfiles) return setLocalError(`A campaign can include up to ${maxProfiles} LinkedIn profiles.`)
    const problem = outreachError(outreach, config)
    if (problem) return setLocalError(problem)
    setLocalError('')
    await onSubmit({
      name: name.trim(),
      brand,
      target_profile_urls: urls,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || '',
      enrich_contacts: enrich,
      ...outreachPayload(outreach, config),
    })
  }

  return <div className="overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <form className="modal linkedInCampaignModal" onSubmit={submit}>
      <div className="modalHead"><div><span className="eyebrow">LINKEDIN LEADS</span><h2>Create LinkedIn campaign</h2></div><button type="button" className="close" onClick={onClose}>×</button></div>
      <p className="sub">Collect comments from these profiles. After leads are saved, you can fill website forms and email every lead. LinkedIn login is not required.</p>
      <label>Create campaign for
        <select value={newBrand ? ADD_OTHER : brand} disabled={addingBrand} onChange={e => {
          setBrandError('')
          if (e.target.value === ADD_OTHER) return setNewBrand({ name: '', website: '', description: '' })
          setNewBrand(null)
          if (e.target.value !== brand) changeBrand(e.target.value)
        }}>
          {brands.map(b => <option key={b.id} value={b.id}>{b.label}</option>)}
          <option value={ADD_OTHER}>Add other</option>
        </select>
        {!newBrand && <small className="sub formHint">Leads and reports from this campaign appear under {brandLabel(brand)}.</small>}
      </label>
      {newBrand && <div className="newBrandFields">
        <div className="two">
          <label>Brand name<input autoFocus maxLength={60} value={newBrand.name} onKeyDown={addOnEnter} onChange={e => setNewBrand({ ...newBrand, name: e.target.value })} placeholder="Brand name" /></label>
          <label>Brand website<input maxLength={240} value={newBrand.website} onKeyDown={addOnEnter} onChange={e => setNewBrand({ ...newBrand, website: e.target.value })} placeholder="https://example.com" /></label>
        </div>
        <label>What does this brand offer?
          <textarea rows={4} maxLength={5000} value={newBrand.description} onChange={e => setNewBrand({ ...newBrand, description: e.target.value })} placeholder="Services, capabilities, and any approved credentials" />
          <small className="sub formHint">Used to write this brand's default AI prompts. The brand also gets its own leads and report in the sidebar.</small>
        </label>
        {brandError && <div className="error" role="alert">{brandError}</div>}
        <div className="campaignActions">
          <button type="button" className="primary" disabled={addingBrand} onClick={addBrand}>{addingBrand ? <LoaderCircle className="spin" size={15} /> : <Plus size={15} />} Add brand</button>
          <button type="button" className="secondary" disabled={addingBrand} onClick={() => { setNewBrand(null); setBrandError(''); setLocalError('') }}>Cancel</button>
        </div>
      </div>}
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
      <ToggleRow checked={enrich} onChange={setEnrich} label="Find business contact details" hint="Looks up publicly available details for the original post authors." />
      <OutreachFields values={outreach} onChange={patch => setOutreach(current => ({ ...current, ...patch }))} config={config} />
      {(localError || error) && <div className="error">{localError || error}</div>}
      <button className="primary full" disabled={loading}>{loading ? <LoaderCircle className="spin" size={17} /> : <Plus size={17} />} {loading ? 'Creating campaign' : 'Create campaign'}</button>
    </form>
  </div>
}
