import { useCallback, useEffect, useState } from 'react'
import { api, fmtBytes, fmtTime, saveFile, saveFileFetch } from '../api'
import type { Job, Page, Resolved } from '../types'
import { Modal, Thumb } from './common'

const PAGE = 10
type Tab = 'files' | 'links'

export const expiresIn = (ts?: number | null) => {
  if (!ts) return ''
  const s = ts - Date.now() / 1000
  if (s <= 0) return 'expiring'
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600)
  return d > 0 ? `${d}d ${h}h left` : h > 0 ? `${h}h left` : 'less than 1h left'
}
const ago = (ts?: number) => {
  if (!ts) return ''
  const s = Date.now() / 1000 - ts
  return s < 90 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`
}

type Props = { version: number; onOpenLink: (url: string) => void; onClose?: () => void }

/** Right-hand library: finished downloads (kept 6 days) and recently fetched links. 10 at a time, "Load more" for the rest. */
export default function Library({ version, onOpenLink, onClose }: Props) {
  const [tab, setTab] = useState<Tab>('files')
  const [files, setFiles] = useState<Page<Job>>({ total: 0, items: [] })
  const [links, setLinks] = useState<Page<Resolved>>({ total: 0, items: [] })
  const [loading, setLoading] = useState(false)
  const [play, setPlay] = useState<Job | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async (which: Tab, more: boolean) => {
    setLoading(true); setError('')
    try {
      if (which === 'files') {
        const r = await api<Page<Job>>(`/api/files?limit=${PAGE}&offset=${more ? files.items.length : 0}`)
        setFiles(old => more ? { total: r.total, items: [...old.items, ...r.items] } : r)
      } else {
        const r = await api<Page<Resolved>>(`/api/history?limit=${PAGE}&offset=${more ? links.items.length : 0}`)
        setLinks(old => more ? { total: r.total, items: [...old.items, ...r.items] } : r)
      }
    } catch (e) { setError((e as Error).message) } finally { setLoading(false) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [files.items.length, links.items.length])

  useEffect(() => { load('files', false); load('links', false) /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [version])

  const delFile = async (id: string) => { try { await api(`/api/jobs/${id}`, { method: 'DELETE' }) } catch { /* already gone */ } load('files', false) }
  const delLink = async (url: string) => { try { await api(`/api/history?url=${encodeURIComponent(url)}`, { method: 'DELETE' }) } catch { /* ignore */ } load('links', false) }

  const page = tab === 'files' ? files : links
  return <aside className="library" aria-label="Library">
    <div className="lib-head">
      <div className="tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === 'files'} className={tab === 'files' ? 'on' : ''} onClick={() => setTab('files')}>Downloads <em>{files.total}</em></button>
        <button type="button" role="tab" aria-selected={tab === 'links'} className={tab === 'links' ? 'on' : ''} onClick={() => setTab('links')}>Recent links <em>{links.total}</em></button>
      </div>
      {onClose && <button type="button" className="icon-btn lib-close" onClick={onClose} aria-label="Close library">✕</button>}
    </div>
    <p className="lib-note">{tab === 'files' ? 'Files on the server are deleted automatically after 6 days.' : 'Tap a link to open its card again.'}</p>

    <div className="lib-list">
      {tab === 'files' && files.items.map(f => <div className="lib-item" key={f.id}>
        <button type="button" className="lib-thumb" onClick={() => setPlay(f)} aria-label={`Play ${f.title}`}>
          <Thumb src={f.thumbnail} /><span className="kind">{f.kind === 'mp3' ? 'MP3' : 'MP4'}</span>
        </button>
        <div className="lib-main">
          <b title={f.title || f.filename || ''}>{f.title || f.filename}</b>
          <span>{[fmtBytes(f.size), f.duration ? fmtTime(f.duration) : '', ago(f.updated)].filter(Boolean).join(' · ')}</span>
          <span className="exp">{expiresIn(f.expires)}</span>
          <div className="lib-actions">
            <button type="button" className="mini primary" onClick={() => f.download_url && saveFileFetch(f.download_url, f.filename)}>Download ↓</button>
            <button type="button" className="mini" onClick={() => setPlay(f)}>Play</button>
            <button type="button" className="mini ghost" onClick={() => delFile(f.id)} aria-label="Delete file">Delete</button>
          </div>
        </div>
      </div>)}
      {tab === 'links' && links.items.map(l => <div className="lib-item" key={l.url}>
        <button type="button" className="lib-thumb" onClick={() => { onOpenLink(l.url); onClose?.() }} aria-label={`Open ${l.title}`}>
          <Thumb src={l.thumbnail} />{l.is_gallery && <span className="kind">{l.gallery_items?.length ?? ''} pics</span>}
        </button>
        <div className="lib-main">
          <b title={l.title}>{l.title}</b>
          <span>{[l.platform, l.duration ? fmtTime(l.duration) : '', ago(l.used)].filter(Boolean).join(' · ')}</span>
          <div className="lib-actions">
            <button type="button" className="mini primary" onClick={() => { onOpenLink(l.url); onClose?.() }}>Open</button>
            <button type="button" className="mini ghost" onClick={() => delLink(l.url)} aria-label="Remove from history">Remove</button>
          </div>
        </div>
      </div>)}
      {!page.items.length && !loading && <div className="lib-empty">{tab === 'files' ? 'Nothing downloaded yet. Finished files will appear here.' : 'Links you fetch will appear here.'}</div>}
      {loading && !page.items.length && Array.from({ length: 3 }, (_, i) => <div className="lib-item sk" key={i}><div className="lib-thumb" /><div className="lib-main"><div className="sk-line w80" /><div className="sk-line w40" /></div></div>)}
      {error && <div className="inline-error" role="alert"><span>{error}</span></div>}
      {page.items.length < page.total && <button type="button" className="load-more" disabled={loading} onClick={() => load(tab, true)}>{loading ? 'Loading…' : `Load more (${page.total - page.items.length})`}</button>}
    </div>

    {play?.download_url && <Modal title={play.title || play.filename || ''} wide onClose={() => setPlay(null)}>
      {play.kind === 'mp3'
        ? <div className="audio-preview"><Thumb src={play.thumbnail} /><audio controls autoPlay src={`${play.download_url}?inline=true`} /></div>
        : <video className="player" controls autoPlay playsInline src={`${play.download_url}?inline=true`} />}
    </Modal>}
  </aside>
}
