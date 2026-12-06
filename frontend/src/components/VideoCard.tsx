import { useCallback, useRef, useState } from 'react'
import { fmtBytes, fmtTime, post, saveFile, usePoll } from '../api'
import type { Job, Resolved } from '../types'
import { Progress } from './common'
import Player, { PlayerApi } from './Player'
import TrimControls from './TrimControls'

const ACTIVE = ['queued', 'downloading', 'processing']
const pickDefault = (q: number[]) => q.find(h => h <= 720) ?? q[0] ?? 0

export default function VideoCard({ v, onRemove, onSaved }: { v: Resolved; onRemove: () => void; onSaved?: () => void }) {
  const [kind, setKind] = useState<'mp4' | 'mp3'>('mp4')
  const [quality, setQuality] = useState(pickDefault(v.qualities))
  const [trimOn, setTrimOn] = useState(false)
  const [start, setStart] = useState(0)
  const [end, setEnd] = useState<number | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState('')
  const saved = useRef('')
  const api = useRef<PlayerApi | null>(null)
  const [now, setNow] = useState<number | null>(null)
  const [tracking, setTracking] = useState(false)
  const [pjob, setPjob] = useState<Job | null>(null)          // small preview copy, only for scrubbing / trimming
  const onTime = useCallback((t: number | null) => setNow(t), [])
  const onTracking = useCallback((t: boolean) => setTracking(t), [])
  const pActive = !!pjob && ACTIVE.includes(pjob.status)
  usePoll<Job>(pActive ? `/api/jobs/${pjob!.id}` : null, j => ACTIVE.includes(j.status), j => {
    setPjob(j)
    if (j.status === 'error') setError(j.error || 'Could not make the preview copy.')
  }, () => setPjob(null))
  const loadPreview = async () => {
    setError('')
    try { setPjob(await post<Job>('/api/jobs', { url: v.url, kind: 'mp4', quality: 360, preview: true })) }
    catch (e) { setError((e as Error).message) }
  }

  const active = !!job && ACTIVE.includes(job.status)
  usePoll<Job>(active ? `/api/jobs/${job!.id}` : null, j => ACTIVE.includes(j.status), j => {
    setJob(j)
    if (j.status === 'done' && j.download_url && saved.current !== j.id) { saved.current = j.id; saveFile(j.download_url, j.filename); onSaved?.() }   // starts the download by itself
    if (j.status === 'error') setError(j.error || 'Download failed.')
  }, () => { setJob(null); setError('The download expired. Please start it again.') })

  const chooseKind = (k: 'mp4' | 'mp3') => { setKind(k); setQuality(k === 'mp4' ? pickDefault(v.qualities) : 192) }
  const clip = trimOn && (start > 0 || (end != null && (!v.duration || end < v.duration)))
  const start_job = async () => {
    setError(''); setJob(null)
    try {
      const j = await post<Job>('/api/jobs', { url: v.url, kind, quality, start: clip && start > 0 ? start : undefined, end: clip && end != null ? end : undefined })
      setJob(j)
    } catch (e) { setError((e as Error).message) }
  }
  const cancel = () => { if (job) post(`/api/jobs/${job.id}/cancel`).catch(() => {}) }

  const qualities = kind === 'mp4' ? [0, ...v.qualities] : v.audio_bitrates.length ? v.audio_bitrates : [128, 192, 320]
  const done = job?.status === 'done'
  const blocked = v.too_long || v.is_live

  return <article className="card video-card">
    <div className="top-wrap">
      <Player v={v} fileUrl={done ? job?.download_url : null} previewFile={pjob?.status === 'done' ? pjob.download_url : null} audio={kind === 'mp3'} onTime={onTime} onTracking={onTracking} apiRef={api} />
      <button type="button" className="remove" onClick={onRemove} aria-label="Remove this card">✕</button>
    </div>
    <div className="card-body">
      <h3 title={v.title}>{v.title}</h3>
      <p className="byline">{v.uploader || 'Video'}{v.too_long && <span className="warning"> · exceeds the length limit</span>}{v.is_live && <span className="warning"> · live stream</span>}</p>

      <div className="seg" role="tablist" aria-label="Format">
        <button type="button" role="tab" aria-selected={kind === 'mp4'} className={kind === 'mp4' ? 'on' : ''} onClick={() => chooseKind('mp4')}>MP4 video</button>
        <button type="button" role="tab" aria-selected={kind === 'mp3'} className={kind === 'mp3' ? 'on' : ''} onClick={() => chooseKind('mp3')}>MP3 audio</button>
      </div>
      <div className="chips" aria-label={kind === 'mp4' ? 'Quality' : 'Bitrate'}>
        {qualities.map(q => <button type="button" key={q} className={q === quality ? 'on' : ''} onClick={() => setQuality(q)}>{kind === 'mp4' ? (q === 0 ? 'Best' : `${q}p`) : `${q} kbps`}</button>)}
      </div>

      <label className="switch"><input type="checkbox" checked={trimOn} onChange={e => setTrimOn(e.target.checked)} /><i /> <span>Download only a clip</span></label>
      {trimOn && <TrimControls duration={v.duration ?? null} start={start} end={end} onChange={(s, e) => { setStart(s); setEnd(e) }}
        now={now} tracking={tracking} onSeek={t => api.current?.seek(t)}
        previewState={pjob?.status === 'done' ? 'ready' : pActive ? 'busy' : 'idle'} previewPct={pjob?.pct ?? 0} onLoadPreview={loadPreview} />}

      {active && job && <Progress job={job} onCancel={cancel} />}
      {error && !active && <div className="inline-error" role="alert"><span>{error}</span></div>}
      {done && job && <div className="ready" role="status"><div><b>Saved to your downloads</b><span>{job.filename}{job.size ? ` · ${fmtBytes(job.size)}` : ''}</span></div>
        <div className="ready-actions"><button type="button" onClick={() => saveFile(job.download_url!, job.filename)}>Save again</button></div></div>}

      {!active && <button type="button" className="download-button" disabled={blocked} onClick={start_job}>
        {error ? 'Try again' : done ? 'Download again' : clip ? `Download clip (${fmtTime((end ?? v.duration ?? 0) - start)})` : kind === 'mp4' ? 'Download video' : 'Download audio'} <span>↓</span>
      </button>}
    </div>

  </article>
}
