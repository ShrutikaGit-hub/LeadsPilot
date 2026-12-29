import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import type { LinkedInProfileOption } from '../../services/linkedinService'

export default function ProfileFilter({
  options,
  selected,
  onChange,
}: {
  options: LinkedInProfileOption[]
  selected: string[]
  onChange: (values: string[]) => void
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const menu = menuRef.current
    if (!open || !menu || !ref.current) return
    const button = ref.current.getBoundingClientRect()
    const width = menu.offsetWidth
    const left = Math.max(8, Math.min(button.left, window.innerWidth - width - 8))
    menu.style.left = `${left - button.left}px`
  }, [open])

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  const summary = selected.length === 0
    ? 'All profiles'
    : selected.length === 1
      ? options.find(o => o.value === selected[0])?.label || '1 profile selected'
      : `${selected.length} profiles selected`
  const term = query.trim().toLowerCase()
  const visible = term ? options.filter(o => `${o.label} ${o.value}`.toLowerCase().includes(term)) : options

  function toggle(value: string) {
    onChange(selected.includes(value) ? selected.filter(v => v !== value) : [...selected, value])
  }

  return <div className="multiSelect" ref={ref}>
    <button type="button" className="multiBtn profileFilterBtn" aria-haspopup="true" aria-expanded={open} title="Filter by the profile that commented"
      onClick={() => { setQuery(''); setOpen(o => !o) }}>
      <span>{summary}</span><ChevronDown size={14} />
    </button>
    {open && <div ref={menuRef} className="multiMenu profileMenu" role="group" aria-label="Profiles">
      {options.length > 8 && <input className="profileMenuSearch" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a profile" aria-label="Find a profile" />}
      {options.length === 0 && <small className="profileMenuEmpty">No profiles yet</small>}
      {options.length > 0 && <label className="multiOption multiAll">
        <input type="checkbox" checked={selected.length === 0} onChange={() => onChange([])} />
        <span>All profiles</span>
      </label>}
      {visible.map(o => <label key={o.value} className="multiOption" title={o.url}>
        <input type="checkbox" checked={selected.includes(o.value)} onChange={() => toggle(o.value)} />
        <span>{o.label}</span>
        <small>{o.leads}</small>
      </label>)}
      {options.length > 0 && visible.length === 0 && <small className="profileMenuEmpty">No matching profiles</small>}
    </div>}
  </div>
}
