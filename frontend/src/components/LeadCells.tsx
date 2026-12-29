import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'

export function ExpandableText({ content, lines = 4, className = '', muted = false }: {
  content?: string | null
  lines?: number
  className?: string
  muted?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [expanded, setExpanded] = useState(false)
  const [overflowing, setOverflowing] = useState(false)
  const body = content?.trim() || ''

  useLayoutEffect(() => {
    const el = ref.current
    if (!el || expanded) return
    const measure = () => setOverflowing(el.scrollHeight > el.clientHeight + 1)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [body, expanded, lines])

  if (!body) return <>—</>
  return <div className={`expandableCell ${className}`}>
    <div
      ref={ref}
      className={`expandableText ${expanded ? '' : 'clamped'} ${muted ? 'faint' : ''}`}
      style={expanded ? undefined : { WebkitLineClamp: lines }}
    >{body}</div>
    {(overflowing || expanded) && <button
      type="button"
      className="readMoreBtn"
      aria-expanded={expanded}
      onClick={() => setExpanded(value => !value)}
    >{expanded ? 'Read less' : 'Read more'}</button>}
  </div>
}

export type InfoLink = { key: string; href: string; label: string; icon: ReactNode; title?: string; external?: boolean }

export function OtherInfo({ links, limit = 4 }: { links: InfoLink[]; limit?: number }) {
  const [expanded, setExpanded] = useState(false)
  if (!links.length) return <>—</>
  const visible = expanded ? links : links.slice(0, limit)
  return <div className={`otherInfo ${expanded ? 'expanded' : ''}`}>
    {visible.map(link => <a
      key={link.key}
      href={link.href}
      title={link.title || link.label}
      {...(link.external ? { target: '_blank', rel: 'noreferrer' } : {})}
    >{link.icon} <span>{link.label}</span></a>)}
    {links.length > limit && <button
      type="button"
      className="readMoreBtn"
      aria-expanded={expanded}
      onClick={() => setExpanded(value => !value)}
    >{expanded ? 'Read less' : `Read more (${links.length - limit})`}</button>}
  </div>
}

export function externalHref(value: string) {
  return /^https?:\/\//i.test(value) ? value : `https://${value}`
}

export function hostLabel(value: string) {
  try {
    return new URL(externalHref(value)).hostname
  } catch {
    return value
  }
}
