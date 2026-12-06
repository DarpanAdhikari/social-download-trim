import { useEffect, useState } from 'react'
import { fmtTime, parseTime } from '../api'

type Props = {
  duration: number | null; start: number; end: number | null; onChange: (start: number, end: number | null) => void
  now?: number | null                 // playhead of the video above (seconds)
  tracking?: boolean                  // can the player above report its time?
  onSeek?: (t: number) => void        // jump the player while dragging a handle
  previewState?: 'idle' | 'busy' | 'ready'
  previewPct?: number
  onLoadPreview?: () => void
}

function TimeField({ label, value, max, onCommit }: { label: string; value: number | null; max: number | null; onCommit: (n: number) => void }) {
  const [text, setText] = useState(fmtTime(value))
  const [focus, setFocus] = useState(false)
  useEffect(() => { if (!focus) setText(fmtTime(value)) }, [value, focus])
  const commit = () => {
    setFocus(false)
    const n = parseTime(text)
    if (n == null) { setText(fmtTime(value)); return }
    onCommit(max != null ? Math.min(n, max) : n)
  }
  return <label className="time-field"><span>{label}</span>
    <input value={text} inputMode="numeric" onFocus={() => setFocus(true)} onChange={e => setText(e.target.value)} onBlur={commit} onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} />
  </label>
}

/** Start / end of the clip: two-handle slider + typed times + quick presets. */
export default function TrimControls({ duration, start, end, onChange, now = null, tracking = false, onSeek, previewState = 'idle', previewPct = 0, onLoadPreview }: Props) {
  const max = duration && duration > 0 ? Math.floor(duration) : null
  const endVal = end ?? max
  const length = endVal != null ? Math.max(0, endVal - start) : null
  const setStart = (n: number, seek = false) => { const v = Math.max(0, Math.min(n, (endVal ?? n + 1) - 1)); onChange(v, end); if (seek) onSeek?.(v) }
  const setEnd = (n: number, seek = false) => { const v = Math.max(start + 1, max != null ? Math.min(n, max) : n); onChange(start, v); if (seek) onSeek?.(v) }
  const here = now != null ? Math.round(now) : null
  const pct = (v: number) => (max ? (v / max) * 100 : 0)
  return <div className="trim">
    {max != null && <div className="range" style={{ ['--a' as string]: `${pct(start)}%`, ['--b' as string]: `${pct(endVal ?? max)}%` }}>
      <div className="range-track"><div className="range-fill" /></div>
      <input type="range" min={0} max={max} step={1} value={start} onChange={e => setStart(Number(e.target.value), true)} aria-label="Clip start" />
      <input type="range" min={0} max={max} step={1} value={endVal ?? max} onChange={e => setEnd(Number(e.target.value), true)} aria-label="Clip end" />
      {tracking && now != null && <div className="playhead" style={{ left: `${pct(Math.min(now, max))}%` }} aria-hidden="true" />}
    </div>}
    {tracking
      ? <div className="mark-row">
          <button type="button" onClick={() => here != null && setStart(here)} disabled={here == null}>⇥ Start here</button>
          <span className="now" aria-live="off">{here != null ? fmtTime(here) : 'press play'}</span>
          <button type="button" onClick={() => here != null && setEnd(here)} disabled={here == null}>End here ⇤</button>
        </div>
      : <div className="trim-hint">
          {previewState === 'busy' ? <><span>Making a small preview copy… {Math.round(previewPct)}%</span><div className="progress"><i style={{ width: `${previewPct}%` }} /></div></>
            : <><span>This site's player can't tell us where you are in the video. Type the times, or</span>
                <button type="button" className="mini" onClick={onLoadPreview} disabled={!onLoadPreview}>Load trimmable preview</button></>}
        </div>}
    <div className="trim-row">
      <TimeField label="Start" value={start} max={max} onCommit={setStart} />
      <div className="trim-len">{length != null ? <><b>{fmtTime(length)}</b><span>clip</span></> : <span>to the end</span>}</div>
      <TimeField label="End" value={endVal} max={max} onCommit={setEnd} />
    </div>
    {max != null && <div className="chips small">
      <button type="button" onClick={() => onChange(0, Math.min(30, max))}>First 30s</button>
      <button type="button" onClick={() => onChange(0, Math.min(60, max))}>First 60s</button>
      <button type="button" onClick={() => onChange(Math.max(0, max - 30), max)}>Last 30s</button>
      <button type="button" onClick={() => onChange(0, null)}>Reset</button>
    </div>}
  </div>
}
