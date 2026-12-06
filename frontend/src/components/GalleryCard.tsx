import { useCallback, useMemo, useRef, useState } from 'react'
import { fmtBytes, post, saveFile, usePoll } from '../api'
import type { GalleryJob, Resolved } from '../types'
import { Thumb } from './common'
import Lightbox from './Lightbox'

const ACTIVE = ['queued', 'downloading']

export default function GalleryCard({ g, onRemove }: { g: Resolved; onRemove: () => void }) {
  const items = g.gallery_items || []
  const [cur, setCur] = useState(0)
  const [selected, setSelected] = useState<Set<number>>(() => new Set(items.map(i => i.index)))
  const [open, setOpen] = useState(false)
  const [job, setJob] = useState<GalleryJob | null>(null)
  const [error, setError] = useState('')
  const saved = useRef('')
  const item = items[cur]

  const active = !!job && ACTIVE.includes(job.status)
  usePoll<GalleryJob>(active ? `/api/gallery-jobs/${job!.id}` : null, j => ACTIVE.includes(j.status), j => {
    setJob(j)
    if (j.status === 'done' && saved.current !== j.id) {
      saved.current = j.id
      if (j.zip_url) saveFile(j.zip_url)
      else { const f = j.items.find(i => i.status === 'done'); if (f) saveFile(`/api/gallery-jobs/${j.id}/file/${f.index}`, f.filename) }
    }
    if (j.status === 'error') setError(j.error || 'Download failed.')
  }, () => { setJob(null); setError('The download expired. Please start it again.') })

  const toggle = useCallback((i: number) => setSelected(old => { const n = new Set(old); if (n.has(i)) n.delete(i); else n.add(i); return n }), [])
  const all = selected.size === items.length
  const videos = useMemo(() => items.filter(i => i.is_video).length, [items])
  const start = async () => {
    setError(''); setJob(null)
    try { setJob(await post<GalleryJob>('/api/gallery-jobs', { url: g.url, selected_indices: all ? undefined : [...selected].sort((a, b) => a - b) })) }
    catch (e) { setError((e as Error).message) }
  }
  const cancel = () => { if (job) post(`/api/gallery-jobs/${job.id}/cancel`).catch(() => {}) }
  const done = job?.status === 'done'
  const label = selected.size === 0 ? 'Select at least one' : done ? 'Download again' : `Download ${selected.size === 1 ? '1 item' : all ? `all ${selected.size} items` : `${selected.size} items`}`

  if (!item) return null
  return <article className="card gallery-card">
    <div className="stage">
      <button type="button" className="stage-img" onClick={() => setOpen(true)} aria-label="Open full-screen viewer">
        <Thumb src={item.display_url} className="stage-media" />
        {item.is_video && <span className="vid big">▶</span>}
      </button>
      {items.length > 1 && <>
        <button type="button" className="nav prev" onClick={() => setCur((cur - 1 + items.length) % items.length)} aria-label="Previous">‹</button>
        <button type="button" className="nav next" onClick={() => setCur((cur + 1) % items.length)} aria-label="Next">›</button>
      </>}
      <span className="platform">{g.platform}</span>
      <span className="gallery-badge">{cur + 1} / {items.length}</span>
      <button type="button" className="remove" onClick={onRemove} aria-label="Remove this card">✕</button>
      <button type="button" className="expand" onClick={() => setOpen(true)} aria-label="Full screen">⤢</button>
      {items.length > 1 && <div className="dots">{items.slice(0, 12).map((_, i) => <i key={i} className={i === cur ? 'on' : ''} />)}{items.length > 12 && <b>+</b>}</div>}
    </div>
    <div className="card-body">
      <h3 title={g.title}>{g.title}</h3>
      <p className="byline">{g.uploader || 'Post'} · {items.length - videos} photo{items.length - videos === 1 ? '' : 's'}{videos ? ` · ${videos} video${videos === 1 ? '' : 's'}` : ''}</p>

      <div className="select-bar">
        <span>{selected.size} of {items.length} selected</span>
        <button type="button" className="link-btn" onClick={() => setSelected(all ? new Set() : new Set(items.map(i => i.index)))}>{all ? 'Select none' : 'Select all'}</button>
      </div>
      <div className="strip">
        {items.map((it, i) => <div key={it.index} className={`strip-item ${i === cur ? 'cur' : ''} ${selected.has(it.index) ? 'sel' : ''}`}>
          <button type="button" className="strip-pic" onClick={() => setCur(i)} aria-label={`Show item ${it.index}`}><Thumb src={it.display_url} />{it.is_video && <span className="vid">▶</span>}</button>
          <button type="button" className="check" onClick={() => toggle(it.index)} aria-pressed={selected.has(it.index)} aria-label={`Select item ${it.index}`}>{selected.has(it.index) ? '✓' : ''}</button>
        </div>)}
      </div>

      {active && job && <div className="job" role="status">
        <div className="progress-label"><span>Downloading {job.stage}</span><span>{Math.round(job.pct)}%</span></div>
        <div className={`progress ${job.pct < 1 ? 'indeterminate' : ''}`}><i style={{ width: job.pct < 1 ? undefined : `${job.pct}%` }} /></div>
        <button type="button" className="link-btn" onClick={cancel}>Cancel</button>
      </div>}
      {error && !active && <div className="inline-error" role="alert"><span>{error}</span></div>}
      {done && job && <div className="ready" role="status">
        <div><b>{job.zip_url ? 'ZIP saved to your downloads' : 'Saved to your downloads'}</b><span>{job.ok_items} of {job.total_items} items{job.items.some(i => i.status === 'error') ? ' (some failed)' : ''}</span></div>
        <div className="ready-actions">{job.zip_url && <button type="button" onClick={() => saveFile(job.zip_url!)}>Save ZIP again</button>}</div>
        <ul className="file-list">{job.items.map(i => <li key={i.index} className={i.status}>
          <span>{i.index}. {i.filename || (i.status === 'error' ? i.error || 'Failed' : 'Skipped')}</span>
          {i.status === 'done' ? <a href={`/api/gallery-jobs/${job.id}/file/${i.index}`} download={i.filename || undefined}>{fmtBytes(i.size) || 'Save'} ↓</a> : <span className="x">✕</span>}
        </li>)}</ul>
      </div>}

      {!active && <button type="button" className="download-button" disabled={selected.size === 0} onClick={start}>{error ? 'Try again' : label} <span>↓</span></button>}
    </div>
    {open && <Lightbox title={g.title} items={items} index={cur} selected={selected} onIndex={setCur} onToggle={toggle} onClose={() => setOpen(false)} />}
  </article>
}
