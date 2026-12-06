import { useCallback, useEffect, useRef } from 'react'
import { proxied } from '../api'
import type { GalleryItem } from '../types'
import { Thumb } from './common'

type Props = { title: string; items: GalleryItem[]; index: number; selected: Set<number>; onIndex: (i: number) => void; onToggle: (itemIndex: number) => void; onClose: () => void }

/** Full-screen carousel viewer: arrows, keyboard, swipe, thumbnail strip, per-item selection, video playback. */
export default function Lightbox({ title, items, index, selected, onIndex, onToggle, onClose }: Props) {
  const item = items[index]
  const touch = useRef<number | null>(null)
  const go = useCallback((d: number) => onIndex((index + d + items.length) % items.length), [index, items.length, onIndex])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      else if (e.key === 'ArrowRight') go(1)
      else if (e.key === 'ArrowLeft') go(-1)
      else if (e.key === ' ' && e.target === document.body) { e.preventDefault(); onToggle(item.index) }
    }
    document.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = prev }
  }, [go, onClose, onToggle, item.index])
  const on = selected.has(item.index)
  return <div className="lightbox" role="dialog" aria-modal="true" aria-label={title}
    onTouchStart={e => { touch.current = e.touches[0].clientX }}
    onTouchEnd={e => { if (touch.current != null) { const dx = e.changedTouches[0].clientX - touch.current; if (Math.abs(dx) > 50) go(dx < 0 ? 1 : -1); touch.current = null } }}>
    <div className="lb-top">
      <span className="lb-count">{index + 1} / {items.length}</span>
      <span className="lb-title">{title}</span>
      <button type="button" className={`pick ${on ? 'on' : ''}`} onClick={() => onToggle(item.index)}>{on ? '✓ Selected' : 'Select'}</button>
      <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">✕</button>
    </div>
    <div className="lb-stage" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      {items.length > 1 && <button type="button" className="nav prev" onClick={() => go(-1)} aria-label="Previous">‹</button>}
      {item.is_video && item.video_url
        ? <video key={item.index} className="lb-media" controls autoPlay playsInline poster={proxied(item.display_url)} src={proxied(item.video_url)} />
        : <img key={item.index} className="lb-media" src={proxied(item.display_url)} alt={`Item ${item.index}`} referrerPolicy="no-referrer" />}
      {items.length > 1 && <button type="button" className="nav next" onClick={() => go(1)} aria-label="Next">›</button>}
    </div>
    <div className="lb-strip">
      {items.map((it, i) => <button type="button" key={it.index} className={`strip-item ${i === index ? 'cur' : ''} ${selected.has(it.index) ? 'sel' : ''}`} onClick={() => onIndex(i)} aria-label={`Item ${it.index}`}>
        <Thumb src={it.display_url} />{it.is_video && <span className="vid">▶</span>}
      </button>)}
    </div>
  </div>
}
