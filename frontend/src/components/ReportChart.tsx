import { useEffect, useRef, useState } from 'react'
import { ChevronDown, PieChart as PieChartIcon } from 'lucide-react'

type ReportStatus = { status: string; label: string; count: number }
export type LeadReport = { total: number; statuses: ReportStatus[] }

// Dropdown with a checkbox per option (multi-select).
export function CheckboxMultiSelect({ options, selected, onChange, placeholder }: {
  options: { value: string; label: string }[]
  selected: string[]
  onChange: (values: string[]) => void
  placeholder: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  const summary = selected.length === 0
    ? placeholder
    : selected.length === 1
      ? options.find(o => o.value === selected[0])?.label || '1 selected'
      : `${selected.length} campaigns selected`

  function toggle(value: string) {
    onChange(selected.includes(value) ? selected.filter(v => v !== value) : [...selected, value])
  }

  return <div className="multiSelect" ref={ref}>
    <button type="button" className="multiBtn" onClick={() => setOpen(o => !o)} aria-expanded={open}>
      <span>{summary}</span><ChevronDown size={14} />
    </button>
    {open && <div className="multiMenu">
      {options.length === 0 && <small className="sub">No campaigns yet</small>}
      {options.length > 0 && <label className="multiOption multiAll">
        <input type="checkbox" checked={selected.length === 0} onChange={() => onChange([])} />
        <span>All campaigns</span>
      </label>}
      {options.map(o => <label key={o.value} className="multiOption">
        <input type="checkbox" checked={selected.includes(o.value)} onChange={() => toggle(o.value)} />
        <span>{o.label}</span>
      </label>)}
    </div>}
  </div>
}

const REPORT_COLORS: Record<string, string> = {
  confirmed: '#16845c',
  attempted: '#3269a8',
  failed: '#c15f47',
  skipped: '#c4922a',
  needs_review: '#6c7c87',
  no_form: '#93a29b',
  no_website: '#b0b8b4',
  not_requested: '#c5cdc8',
  submitted: '#16845c',
  sent: '#16845c',
  bounced: '#c15f47',
  email_failed: '#8e3b2e',
  no_email: '#b0b8b4',
  stopped: '#6c7c87',
  clicked: '#16845c',
  opened: '#3269a8',
  not_opened: '#c5cdc8',
  not_clicked: '#c5cdc8',
  relevant: '#16845c',
  not_relevant: '#c15f47',
  unmarked: '#c5cdc8',
  'Address not found': '#c15f47',
  'Message blocked': '#c4922a',
  'Delivery delayed': '#3269a8',
  'Delivery failed': '#6c7c87',
}

function reportColor(status: string, index: number) {
  return REPORT_COLORS[status] || ['#7c6bb0', '#3d8b8b', '#b06b7c', '#6b8fb0', '#c4922a', '#16845c', '#8a6d4f', '#93a29b'][index % 8]
}

export default function ReportChart({ report, totalLabel = 'Total leads' }: { report: LeadReport; totalLabel?: string }) {
  const [activeLabel, setActiveLabel] = useState<string | null>(null)
  const slices = report.statuses.filter(item => item.count > 0)
  if (!report.total || !slices.length) {
    return <div className="empty compact"><PieChartIcon size={24} /><h3>No report data</h3><p>Leads matching these filters will appear in the chart.</p></div>
  }
  return <div className="reportLayout">
    <PieChart
      slices={slices.map((item, index) => ({ label: item.label, value: item.count, color: reportColor(item.status, index) }))}
      total={report.total}
      activeLabel={activeLabel}
      onActive={setActiveLabel}
    />
    <div className="reportLegend">
      <div className="reportTotal"><span>{totalLabel}</span><strong>{report.total}</strong></div>
      {slices.map((item, index) => <div
        key={item.status}
        className={`legendRow ${activeLabel === item.label ? 'active' : ''} ${activeLabel && activeLabel !== item.label ? 'dim' : ''}`}
        onMouseEnter={() => setActiveLabel(item.label)}
        onMouseLeave={() => setActiveLabel(null)}
      >
        <span className="legendSwatch" style={{ background: reportColor(item.status, index) }}></span>
        <span>{item.label}</span>
        <b>{item.count}</b>
        <small>{Math.round((item.count / report.total) * 100)}%</small>
      </div>)}
    </div>
  </div>
}

type PieSlice = { label: string; value: number; color: string }

function PieChart({ slices, total, activeLabel, onActive }: {
  slices: PieSlice[]
  total: number
  activeLabel: string | null
  onActive: (label: string | null) => void
}) {
  const [tip, setTip] = useState<{ x: number; y: number } | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const cx = 130
  const cy = 130
  const r = 104
  let angle = -Math.PI / 2
  const active = slices.find(s => s.label === activeLabel)

  function move(e: React.MouseEvent) {
    const rect = wrapRef.current?.getBoundingClientRect()
    if (rect) setTip({ x: e.clientX - rect.left, y: e.clientY - rect.top })
  }

  const paths = slices.map(slice => {
    const portion = slice.value / total
    const sweep = portion * Math.PI * 2
    const start = angle
    angle += sweep
    const isActive = activeLabel === slice.label
    const mid = start + sweep / 2
    const shift = isActive && slices.length > 1 ? 7 : 0
    const transform = `translate(${Math.cos(mid) * shift} ${Math.sin(mid) * shift})`
    const common = {
      className: `pieSlice ${isActive ? 'active' : ''} ${activeLabel && !isActive ? 'dim' : ''}`,
      fill: slice.color,
      transform,
      onMouseEnter: () => onActive(slice.label),
      onMouseMove: move,
      onMouseLeave: () => { onActive(null); setTip(null) },
    }
    if (portion >= 0.999) {
      return <circle key={slice.label} {...common} cx={cx} cy={cy} r={r} />
    }
    const x1 = cx + r * Math.cos(start)
    const y1 = cy + r * Math.sin(start)
    const x2 = cx + r * Math.cos(angle)
    const y2 = cy + r * Math.sin(angle)
    const large = sweep > Math.PI ? 1 : 0
    return <path key={slice.label} {...common} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2} Z`} />
  })
  return <div className="pieWrap" ref={wrapRef}>
    <svg className="pieChart" viewBox="0 0 260 260" role="img" aria-label="Lead status pie chart">{paths}</svg>
    {active && tip && <div className="pieTooltip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
      <span className="legendSwatch" style={{ background: active.color }}></span>
      <div><b>{active.label}</b><small>{active.value} lead{active.value === 1 ? '' : 's'} · {Math.round((active.value / total) * 1000) / 10}%</small></div>
    </div>}
  </div>
}

