import { ReactNode, useEffect, useState } from 'react'
import { fmtEta, fmtSpeed, proxied } from '../api'
import type { Job } from '../types'

/** Image through the safe proxy, with a friendly placeholder if the source refuses to load. */
export function Thumb({ src, alt = '', className = '' }: { src?: string | null; alt?: string; className?: string }) {
  const [failed, setFailed] = useState(false)
  useEffect(() => setFailed(false), [src])
  if (!src || failed) return <div className={`ph ${className}`} aria-label="No preview"><svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="16" rx="3" /><circle cx="9" cy="10" r="1.8" /><path d="m4 18 5-5 4 4 3-3 4 4" /></svg></div>
  return <img className={className} src={proxied(src)} alt={alt} loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} />
}

export function PlayButton({ onClick, label = 'Preview' }: { onClick: () => void; label?: string }) {
  return <button type="button" className="play" onClick={onClick} aria-label={label}><svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5Z" /></svg></button>
}

const STAGE: Record<string, string> = { queued: 'Waiting in queue', downloading: 'Downloading', processing: 'Merging and converting', done: 'Done' }

export function Progress({ job, onCancel }: { job: Job; onCancel?: () => void }) {
  const pct = Math.max(0, Math.min(100, job.pct || 0))
  const indeterminate = pct < 1
  const meta = [fmtSpeed(job.speed), fmtEta(job.eta)].filter(Boolean).join(' · ')
  return <div className="job" role="status" aria-live="polite">
    <div className="progress-label"><span>{STAGE[job.status] || job.stage}{meta && <em> · {meta}</em>}</span><span>{indeterminate ? '' : `${Math.round(pct)}%`}</span></div>
    <div className={`progress ${indeterminate ? 'indeterminate' : ''}`}><i style={{ width: indeterminate ? undefined : `${pct}%` }} /></div>
    {onCancel && <button type="button" className="link-btn" onClick={onCancel}>Cancel</button>}
  </div>
}

export function Modal({ title, onClose, children, wide }: { title?: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = prev }
  }, [onClose])
  return <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <div className={`modal ${wide ? 'wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
      <div className="modal-head"><span>{title}</span><button type="button" className="icon-btn" onClick={onClose} aria-label="Close">✕</button></div>
      <div className="modal-body">{children}</div>
    </div>
  </div>
}

export function SkeletonCard() {
  return <article className="card skeleton" aria-hidden="true"><div className="thumb" /><div className="card-body"><div className="sk-line w80" /><div className="sk-line w40" /><div className="sk-line w100 tall" /><div className="sk-line w100 tall" /></div></article>
}
