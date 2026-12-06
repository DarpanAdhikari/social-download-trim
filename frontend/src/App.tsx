import { useEffect, useRef, useState } from 'react'
import { post } from './api'
import type { Resolved } from './types'
import GalleryCard from './components/GalleryCard'
import VideoCard from './components/VideoCard'
import Library from './components/Library'
import { SkeletonCard } from './components/common'

type Failure = { url: string; error: string }
type Turn = { id: number; links: string[]; loading: boolean; items: Resolved[]; failures: Failure[]; error?: string }
const read = (k: string, d: string) => { try { return localStorage.getItem(k) ?? d } catch { return d } }
const write = (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } }

export function AppWithSettings() {
  const [text, setText] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const [dark, setDark] = useState(read('ev-theme', 'dark') !== 'light')
  const [libVersion, setLibVersion] = useState(0)
  const [libOpen, setLibOpen] = useState(false)
  const [clipError, setClipError] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  const boxRef = useRef<HTMLTextAreaElement>(null)
  const nextId = useRef(1)
  useEffect(() => write('ev-theme', dark ? 'dark' : 'light'), [dark])
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [turns])
  useEffect(() => { const b = boxRef.current; if (b) { b.style.height = 'auto'; b.style.height = Math.min(b.scrollHeight, 150) + 'px' } }, [text])

  const lines = text.split('\n').map(l => l.trim()).filter(Boolean)
  const busy = turns.some(t => t.loading)

  const run = async (links: string[]) => {
    const id = nextId.current++
    setTurns(t => [...t, { id, links, loading: true, items: [], failures: [] }])
    try {
      const r = await post<{ items: Resolved[]; errors: Failure[] }>('/api/resolve', { url: links.join('\n') })
      setTurns(t => t.map(x => x.id === id ? { ...x, loading: false, items: r.items, failures: r.errors || [] } : x))
      setLibVersion(v => v + 1)
    } catch (e) { setTurns(t => t.map(x => x.id === id ? { ...x, loading: false, error: (e as Error).message } : x)) }
  }
  const send = () => { if (!lines.length || busy) return; const l = lines; setText(''); setClipError(''); run(l) }
  const paste = async () => {
    try { const t = await navigator.clipboard.readText(); if (t) setText(old => (old.trim() ? old.trimEnd() + '\n' : '') + t.trim()); boxRef.current?.focus() }
    catch { setClipError('Your browser blocked clipboard access. Press Ctrl+V in the box instead.') }
  }
  const removeItem = (turnId: number, it: Resolved) => setTurns(t => t.map(x => x.id === turnId ? { ...x, items: x.items.filter(i => i !== it) } : x))

  return (
    <main className={`app shell ${dark ? 'dark' : 'light'}`}>
      <section className="chat">
        <header className="topbar">
          <a className="brand" href="/"><span className="brand-mark">EV</span><span>extract<span className="muted">video</span></span></a>
          <div className="top-actions">
            <button className="theme lib-toggle" onClick={() => setLibOpen(true)} aria-label="Open library">☰</button>
            <button className="theme" onClick={() => setDark(!dark)} aria-label="Toggle theme">{dark ? '☼' : '☾'}</button>
          </div>
        </header>

        <div className="thread" aria-live="polite">
          {turns.length === 0 && <div className="welcome">
            <div className="eyebrow"><i /> VIDEO EXTRACTOR</div>
            <h1>Paste a link.<br /><em>Get your file.</em></h1>
            <p>YouTube, TikTok, Instagram, Facebook, X and more. Preview it, trim a clip if you like, then download as MP4 or MP3.</p>
          </div>}
          {turns.map(t => <div className="turn" key={t.id}>
            <div className="bubble-user">{t.links.map((l, i) => <div key={i}>{l}</div>)}</div>
            <div className="replies">
              {t.loading && t.links.slice(0, 4).map((_, i) => <SkeletonCard key={i} />)}
              {t.error && <div className="error" role="alert">{t.error}</div>}
              {t.failures.map(f => <div className="error" role="alert" key={f.url}><b>{f.url.length > 50 ? f.url.slice(0, 50) + '…' : f.url}</b> — {f.error}</div>)}
              {t.items.map(v => v.is_gallery && v.gallery_items?.length
                ? <GalleryCard key={v.url} g={v} onRemove={() => removeItem(t.id, v)} />
                : <VideoCard key={v.url} v={v} onRemove={() => removeItem(t.id, v)} onSaved={() => setLibVersion(x => x + 1)} />)}
            </div>
          </div>)}
          <div ref={endRef} />
        </div>

        <div className="composer">
          {clipError && <div className="inline-error" role="alert"><span>{clipError}</span></div>}
          <div className="composer-box">
            <textarea ref={boxRef} value={text} rows={1} onChange={e => setText(e.target.value)} placeholder="Paste a video or post link…  (one per line)" aria-label="Link"
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }} />
            <button type="button" className="ghost" onClick={paste}>Paste</button>
            <button type="button" className="send" onClick={send} disabled={busy || !lines.length} aria-label="Find">{busy ? <i className="spin" /> : (lines.length > 1 ? 'Find ' + lines.length : 'Find ↗')}</button>
          </div>
          <p className="composer-hint">Only download content you own or have permission to use.</p>
        </div>
      </section>

      <div className={`lib-wrap ${libOpen ? 'open' : ''}`} onMouseDown={e => { if (e.target === e.currentTarget) setLibOpen(false) }}>
        <Library version={libVersion} onOpenLink={u => run([u])} onClose={() => setLibOpen(false)} />
      </div>
    </main>
  )
}