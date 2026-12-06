import { useEffect, useRef } from 'react'

export async function api<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try { response = await fetch(path, init) } catch { throw new Error('Cannot reach the server. Is the backend running?') }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error((typeof body.detail === 'string' && body.detail) || `Request failed (${response.status})`)
  }
  return (response.status === 204 ? null : await response.json()) as T
}
export const post = <T,>(path: string, body?: unknown) =>
  api<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })

/** Thumbnails / carousel images go through our server so hot-link blocking and expiring CDN links do not break previews. */
export const proxied = (url?: string | null) => (url ? `/api/media?u=${encodeURIComponent(url)}` : '')

/** Save a file the server created. The server sends it as an attachment, so the page does not navigate away. */
export function saveFile(url: string, name?: string | null) {
  const a = document.createElement('a')
  a.href = url
  if (name) a.download = name
  a.rel = 'noopener'
  document.body.appendChild(a); a.click(); a.remove()
}

/** More robust download using fetch + blob (forces Save As dialog in more cases) */
export async function saveFileFetch(url: string, name?: string | null) {
  try {
    const resp = await fetch(url, { credentials: 'same-origin' })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const blob = await resp.blob()
    const blobUrl = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = blobUrl
    a.download = name || 'download'
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(blobUrl)
  } catch (e) {
    console.error('saveFileFetch failed, falling back to simple download:', e)
    saveFile(url, name)
  }
}

export const fmtTime = (sec?: number | null) => {
  if (sec == null || !isFinite(sec)) return '0:00'
  const n = Math.max(0, Math.floor(sec)), h = Math.floor(n / 3600), m = Math.floor((n % 3600) / 60), s = n % 60
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`
}
export function parseTime(text: string): number | null {
  const t = text.trim()
  if (!t) return null
  const parts = t.split(':')
  if (parts.length > 3 || !parts.every(p => /^\d+(\.\d+)?$/.test(p))) return null
  return parts.reduce((acc, p) => acc * 60 + parseFloat(p), 0)
}
export const fmtBytes = (n?: number | null) => {
  if (!n) return ''
  const u = ['B', 'KB', 'MB', 'GB']; let i = 0, v = n
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`
}
export const fmtSpeed = (bps?: number | null) => (bps ? `${fmtBytes(bps)}/s` : '')
export const fmtEta = (s?: number | null) => (s == null ? '' : s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s left` : `${s}s left`)

/** Poll `path` until `isActive` says the job is finished. One hook per component, so it is always safe to call. */
export function usePoll<T>(path: string | null, isActive: (t: T) => boolean, onData: (t: T) => void, onGone: () => void, ms = 700) {
  const cb = useRef({ isActive, onData, onGone })
  cb.current = { isActive, onData, onGone }
  useEffect(() => {
    if (!path) return
    let stop = false
    let timer: number | undefined
    const tick = async () => {
      try {
        const r = await fetch(path)
        if (stop) return
        if (r.status === 404) { cb.current.onGone(); return }
        if (r.ok) {
          const d = (await r.json()) as T
          if (stop) return
          cb.current.onData(d)
          if (!cb.current.isActive(d)) return
        }
      } catch { /* network blip: try again */ }
      if (!stop) timer = window.setTimeout(tick, ms)
    }
    tick()
    return () => { stop = true; if (timer) window.clearTimeout(timer) }
  }, [path, ms])
}
