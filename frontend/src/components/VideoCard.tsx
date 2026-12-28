import { useCallback, useEffect, useRef, useState } from 'react'
import { fmtBytes, fmtTime, post, saveFile, usePoll } from '../api'
import type { Job, Resolved, Transcript, AudioTrack } from '../types'
import { Progress } from './common'
import Player, { PlayerApi } from './Player'
import TrimControls from './TrimControls'

const ACTIVE = ['queued', 'downloading', 'processing']
const pickDefault = (q: number[]) => q.find(h => h <= 720) ?? q[0] ?? 0
type CaptionTarget = 'YouTube' | 'Facebook' | 'X' | 'TikTok' | 'Instagram' | 'Other'
type TranscriptFormat = 'srt' | 'vtt' | 'sbv' | 'txt'
const captionFormats: Record<CaptionTarget, TranscriptFormat[]> = {
  YouTube: ['srt', 'vtt', 'sbv', 'txt'], Facebook: ['srt', 'txt'], X: ['srt', 'txt'],
  TikTok: ['srt', 'txt'], Instagram: ['srt', 'txt'], Other: ['srt', 'vtt', 'sbv', 'txt'],
}
const initialCaptionTarget = (platform: string): CaptionTarget => {
  const key = platform.toLowerCase()
  if (key.includes('youtube')) return 'YouTube'
  if (key.includes('facebook')) return 'Facebook'
  if (key.includes('tiktok')) return 'TikTok'
  if (key.includes('instagram')) return 'Instagram'
  if (key.includes('twitter') || key === 'x') return 'X'
  return 'Other'
}
const captionTargetNote: Record<CaptionTarget, string> = {
  YouTube: 'YouTube accepts SRT, VTT, and SBV caption files. SRT is the recommended general-purpose choice.',
  Facebook: 'Facebook video captions use SRT files. The platform may require a locale in the filename.',
  X: 'X accepts SRT caption files for video posts.',
  TikTok: 'TikTok provides in-app captions. Use SRT as an editor file; direct sidecar upload is not consistently documented.',
  Instagram: 'Instagram provides in-app captions. Use SRT as an editor file; direct sidecar upload is not documented.',
  Other: 'SRT is the broadest compatibility choice. VTT and SBV are also available for platforms and editors that accept them.',
}
const formatTimestamp = (seconds: number, separator: '.' | ',', padHours = true) => {
  const ms = Math.max(0, Math.round(seconds * 1000))
  const hh = Math.floor(ms / 3600000), mm = Math.floor(ms / 60000) % 60, ss = Math.floor(ms / 1000) % 60, rem = ms % 1000
  return `${padHours ? String(hh).padStart(2, '0') : hh}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')}${separator}${String(rem).padStart(3, '0')}`
}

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
  const transcriptLanguages = v.transcript_languages ?? []
  const defaultTranscriptLanguage = transcriptLanguages.find(t => t.code.toLowerCase() === 'en') ?? transcriptLanguages.find(t => t.code.toLowerCase().startsWith('en-')) ?? transcriptLanguages[0]
  const [transcriptLanguage, setTranscriptLanguage] = useState(defaultTranscriptLanguage?.code ?? '')
  const [transcript, setTranscript] = useState<Transcript | null>(null)
  const [captionTarget, setCaptionTarget] = useState<CaptionTarget>(() => initialCaptionTarget(v.platform))
  const [transcriptFormat, setTranscriptFormat] = useState<TranscriptFormat>('srt')
  const [transcriptOpen, setTranscriptOpen] = useState(false)
  const [transcriptLoading, setTranscriptLoading] = useState(false)
  const [transcriptError, setTranscriptError] = useState('')
  const transcriptRequest = useRef(0)

  // Audio track selection
  const audioTracks = v.audio_tracks ?? []
  const defaultAudioTrack = audioTracks.find(t => t.code === 'en') ?? audioTracks.find(t => t.code !== 'und')
  const [audioLanguage, setAudioLanguage] = useState(defaultAudioTrack?.code ?? '')

  useEffect(() => {
    const language = defaultTranscriptLanguage?.code
    if (!language) return
    setTranscriptLanguage(language)
    const request = ++transcriptRequest.current
    setTranscriptLoading(true); setTranscriptError('')
    post<Transcript>('/api/transcript', { url: v.url, language })
      .then(data => { if (request === transcriptRequest.current) setTranscript(data) })
      .catch(e => { if (request === transcriptRequest.current) setTranscriptError((e as Error).message) })
      .finally(() => { if (request === transcriptRequest.current) setTranscriptLoading(false) })
    return () => { if (request === transcriptRequest.current) transcriptRequest.current++ }
  }, [v.url, defaultTranscriptLanguage?.code])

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

  const loadTranscript = async (language = transcriptLanguage) => {
    if (!language) return
    const request = ++transcriptRequest.current
    setTranscriptLoading(true); setTranscriptError(''); setTranscript(null)
    try {
      const data = await post<Transcript>('/api/transcript', { url: v.url, language })
      if (request === transcriptRequest.current) setTranscript(data)
    } catch (e) {
      if (request === transcriptRequest.current) setTranscriptError((e as Error).message)
    } finally { if (request === transcriptRequest.current) setTranscriptLoading(false) }
  }

  const toggleTranscript = () => {
    const open = !transcriptOpen
    setTranscriptOpen(open)
    if (open && !transcript && !transcriptLoading && transcriptLanguage) void loadTranscript(transcriptLanguage)
  }

  const clip = trimOn && (start > 0 || (end != null && (!v.duration || end < v.duration)))

  const saveTranscript = (format: TranscriptFormat = transcriptFormat) => {
    if (!transcript) return
    const base = (v.title || 'transcript').normalize('NFKD').replace(/[^\w.-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 80) || 'transcript'
    const clipEnd = end ?? v.duration ?? Infinity
    const segments = clip
      ? transcript.segments.filter(s => s.start != null && s.end != null && s.end > start && s.start < clipEnd).map(s => ({
          ...s, start: Math.max(s.start!, start) - start, end: Math.min(s.end!, clipEnd) - start,
        }))
      : transcript.segments
    const body = format === 'txt'
      ? segments.map(s => s.text).join('\n')
      : format === 'vtt'
      ? `WEBVTT\n\n${segments.filter(s => s.start != null && s.end != null).map(s => `${formatTimestamp(s.start!, '.')} --> ${formatTimestamp(s.end!, '.')}\n${s.text}`).join('\n\n')}\n`
      : format === 'sbv'
      ? segments.filter(s => s.start != null && s.end != null).map(s => `${formatTimestamp(s.start!, '.', false)},${formatTimestamp(s.end!, '.', false)}\n${s.text}`).join('\n\n') + '\n'
      : segments.filter(s => s.start != null && s.end != null).map((s, i) => `${i + 1}\n${formatTimestamp(s.start!, ',')} --> ${formatTimestamp(s.end!, ',')}\n${s.text}`).join('\n\n') + '\n'
    const range = clip ? `_clip_${fmtTime(start).replace(/:/g, '-')}-${end == null ? 'end' : fmtTime(end).replace(/:/g, '-')}` : ''
    const mime = format === 'vtt' ? 'text/vtt;charset=utf-8' : 'text/plain;charset=utf-8'
    const blobUrl = URL.createObjectURL(new Blob([body], { type: mime }))
    const a = document.createElement('a'); a.href = blobUrl; a.download = `${base}${range}.${transcript.language}.${format}`; document.body.appendChild(a); a.click(); a.remove()
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
  }

  const active = !!job && ACTIVE.includes(job.status)
  usePoll<Job>(active ? `/api/jobs/${job!.id}` : null, j => ACTIVE.includes(j.status), j => {
    setJob(j)
    if (j.status === 'done' && j.download_url && saved.current !== j.id) { saved.current = j.id; saveFile(j.download_url, j.filename); onSaved?.() }   // starts the download by itself
    if (j.status === 'error') setError(j.error || 'Download failed.')
  }, () => { setJob(null); setError('The download expired. Please start it again.') })

  const chooseKind = (k: 'mp4' | 'mp3') => { setKind(k); setQuality(k === 'mp4' ? pickDefault(v.qualities) : 192) }

  const start_job = async () => {
    setError(''); setJob(null)
    try {
      const j = await post<Job>('/api/jobs', {
        url: v.url,
        kind,
        quality,
        start: clip && start > 0 ? start : undefined,
        end: clip && end != null ? end : undefined,
        audio_language: audioLanguage || undefined,
      })
      setJob(j)
    } catch (e) { setError((e as Error).message) }
  }

  const cancel = () => { if (job) post(`/api/jobs/${job.id}/cancel`).catch(() => {}) }

  const qualities = kind === 'mp4' ? [0, ...v.qualities] : v.audio_bitrates.length ? v.audio_bitrates : [128, 192, 320]
  const done = job?.status === 'done'
  const transcriptClock = now == null ? null : now + (done && clip ? start : 0)
  const activeTranscriptIndex = transcript && transcriptClock != null
    ? transcript.segments.findIndex(s => s.start != null && s.end != null && transcriptClock >= s.start && transcriptClock < s.end)
    : -1
  // Long sources can still be downloaded as a bounded clip. The server checks
  // that the requested range is within the configured clip limit.
  const blocked = (v.too_long && !clip && !v.is_live) || v.is_upcoming

  return <article className="card video-card">
    <div className="top-wrap">
      <Player v={v} fileUrl={done ? job?.download_url : null} previewFile={pjob?.status === 'done' ? pjob.download_url : null} audio={kind === 'mp3'} onTime={onTime} onTracking={onTracking} apiRef={api} />
      <button type="button" className="remove" onClick={onRemove} aria-label="Remove this card">✕</button>
    </div>
    <div className="card-body">
      <h3 title={v.title}>{v.title}</h3>
      <p className="byline">{v.uploader || 'Video'}{v.too_long && !v.is_live && <span className="warning"> · long source; {clip ? 'clip only' : 'select a clip to download'}</span>}{v.is_live && <span className="warning"> · live now; download starts from the current point and runs until the stream ends or you cancel</span>}{v.is_upcoming && <span className="warning"> · scheduled live stream has not started</span>}</p>

      <div className="seg" role="tablist" aria-label="Format">
        <button type="button" role="tab" aria-selected={kind === 'mp4'} className={kind === 'mp4' ? 'on' : ''} onClick={() => chooseKind('mp4')}>MP4 video</button>
        <button type="button" role="tab" aria-selected={kind === 'mp3'} className={kind === 'mp3' ? 'on' : ''} onClick={() => chooseKind('mp3')}>MP3 audio</button>
      </div>
      <div className="chips" aria-label={kind === 'mp4' ? 'Quality' : 'Bitrate'}>
        {qualities.map(q => <button type="button" key={q} className={q === quality ? 'on' : ''} onClick={() => setQuality(q)}>{kind === 'mp4' ? (q === 0 ? 'Best' : `${q}p`) : `${q} kbps`}</button>)}
      </div>

      {audioTracks.length > 1 && (
        <div className="chips" aria-label="Audio language">
          <label style={{fontSize: '0.8rem', opacity: 0.7, marginRight: '0.5rem'}}>Audio:</label>
          {audioTracks.map(t => (
            <button
              type="button"
              key={t.code}
              className={t.code === audioLanguage ? 'on' : ''}
              onClick={() => setAudioLanguage(t.code)}
              title={`${t.label} · ${t.abr ? Math.round(t.abr) + ' kbps' : ''} · ${t.acodec}`}
            >
              {t.label.toUpperCase()}
            </button>
          ))}
        </div>
      )}

      <label className="switch"><input type="checkbox" checked={trimOn} onChange={e => setTrimOn(e.target.checked)} /><i /> <span>Download only a clip</span></label>
      {trimOn && <TrimControls duration={v.duration ?? null} start={start} end={end} onChange={(s, e) => { setStart(s); setEnd(e) }}
        now={now} tracking={tracking} onSeek={t => api.current?.seek(t)}
        previewState={pjob?.status === 'done' ? 'ready' : pActive ? 'busy' : 'idle'} previewPct={pjob?.pct ?? 0} onLoadPreview={loadPreview} />}

      <div className="transcript-tools">
        <button type="button" className="mini transcript-toggle" onClick={toggleTranscript} disabled={!transcriptLanguages.length}>
          {transcriptLanguages.length ? `${transcriptOpen ? 'Hide' : 'Show'} transcript` : 'Transcript unavailable'}
        </button>
        {transcriptOpen && transcriptLanguages.length > 0 && <section className="transcript-panel" aria-label="Transcript">
          <div className="transcript-head">
            <div className="transcript-export-selects">
            <label>Language
              <select value={transcriptLanguage} onChange={e => { const lang = e.target.value; setTranscriptLanguage(lang); void loadTranscript(lang) }}>
                {transcriptLanguages.map(t => <option key={t.code} value={t.code}>{t.label}{t.automatic ? ' · auto' : ''}</option>)}
              </select>
            </label>
            <label>Prepare for
              <select value={captionTarget} onChange={e => setCaptionTarget(e.target.value as CaptionTarget)}>
                {(Object.keys(captionFormats) as CaptionTarget[]).map(target => <option key={target} value={target}>{target}</option>)}
              </select>
            </label>
            <label>File format
              <select value={transcriptFormat} onChange={e => setTranscriptFormat(e.target.value as TranscriptFormat)}>
                {captionFormats[captionTarget].map(format => <option key={format} value={format}>.{format}{format === 'txt' ? ' — plain text' : format === 'srt' ? ' — SubRip' : format === 'vtt' ? ' — WebVTT' : ' — SubViewer'}</option>)}
              </select>
            </label>
            </div>
            {transcript && <button type="button" className="mini transcript-download" onClick={() => saveTranscript()}>
              Download {clip ? 'clip ' : ''}transcript (.{transcriptFormat})
            </button>}
          </div>
          <p className="transcript-note">{captionTargetNote[captionTarget]} TXT is text only and has no timing.</p>
          {clip && transcript && <p className="transcript-note">Clip transcript uses the selected language ({transcript.language}), includes cues inside the selected range, and resets timestamps to the clip start.</p>}
          {!tracking && transcript && <p className="transcript-note">This player does not expose its play position, so timed highlighting and seeking are unavailable.</p>}
          {transcriptLoading && <p className="transcript-note">Fetching captions…</p>}
          {transcriptError && <p className="transcript-error" role="alert">{transcriptError}</p>}
          {transcript && <div className="transcript-lines" aria-live="off">
            {transcript.segments.map((segment, i) => <button type="button" key={`${segment.start ?? 'u'}-${i}`}
              ref={i === activeTranscriptIndex ? node => node?.scrollIntoView({ block: 'nearest' }) : undefined}
              className={`transcript-line ${i === activeTranscriptIndex ? 'current' : ''}`}
              disabled={!tracking || segment.start == null || (done && clip && (segment.start < start || (end != null && segment.start > end)))}
              onClick={() => segment.start != null && api.current?.seek(segment.start - (done && clip ? start : 0))}>
              {segment.start != null && <time>{fmtTime(segment.start)}</time>}<span>{segment.text}</span>
            </button>)}
          </div>}
        </section>}
      </div>

      {active && job && <Progress job={job} onCancel={cancel} />}
      {error && !active && <div className="inline-error" role="alert"><span>{error}</span></div>}
      {done && job && <div className="ready" role="status"><div><b>Saved to your downloads</b><span>{job.filename}{job.size ? ` · ${fmtBytes(job.size)}` : ''}</span></div>
        <div className="ready-actions"><button type="button" onClick={() => saveFile(job.download_url!, job.filename)}>Save again</button>
          {clip && transcriptLanguages.length > 0 && <button type="button" disabled={!transcript} onClick={() => saveTranscript()}>{transcript ? `Save ${transcript.language} clip transcript (.${transcriptFormat})` : transcriptLoading ? 'Loading captions…' : 'Captions unavailable'}</button>}
        </div></div>}

      {!active && <button type="button" className="download-button" disabled={blocked} onClick={start_job}>
        {error ? 'Try again' : done ? 'Download again' : clip ? `Download clip (${fmtTime((end ?? v.duration ?? 0) - start)})` : kind === 'mp4' ? 'Download video' : 'Download audio'} <span>↓</span>
      </button>}
    </div>

  </article>
}
