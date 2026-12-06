import { MutableRefObject, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { fmtTime, proxied } from '../api'
import { embedFor, ytCmd, ytListen } from '../embeds'
import { PlayButton, Thumb } from './common'
import type { Resolved } from '../types'

export type PlayerApi = { seek: (t: number) => void }
type Props = {
  v: Resolved
  fileUrl?: string | null          // the finished download
  previewFile?: string | null      // small throw-away copy made only for scrubbing / trimming
  audio?: boolean
  onTime?: (t: number | null) => void
  onTracking?: (canTrack: boolean) => void
  apiRef?: MutableRefObject<PlayerApi | null>
}

/**
 * The whole top of a card. Picks the best player for the link:
 *   1. your downloaded file / preview copy   -> native <video>, full timeline
 *   2. a direct video address from the site  -> native <video> through our proxy, full timeline
 *   3. YouTube / Vimeo embed                 -> their player, timeline through their messaging API
 *   4. Facebook / TikTok / Instagram / X / Dailymotion embed -> their player, no timeline available
 * It never shows a black box: a player that fails falls back to the next one, then to a clear message.
 */
export default function Player({ v, fileUrl, previewFile, audio, onTime, onTracking, apiRef }: Props) {
  const [playing, setPlaying] = useState(false)
  const [nativeFailed, setNativeFailed] = useState(false)
  const [loading, setLoading] = useState(false)
  const videoRef = useRef<HTMLVideoElement | HTMLAudioElement | null>(null)
  const frameRef = useRef<HTMLIFrameElement | null>(null)
  const embed = embedFor(v)

  const own = fileUrl || previewFile
  const nativeSrc = own ? `${own}?inline=true` : (v.preview_url && !nativeFailed ? proxied(v.preview_url) : null)
  const mode: 'native' | 'embed' | 'none' = nativeSrc ? 'native' : embed ? 'embed' : 'none'
  const tracking = mode === 'native' || (mode === 'embed' && !!embed?.api)

  useEffect(() => { onTracking?.(tracking) }, [tracking, onTracking])
  useEffect(() => { setNativeFailed(false) }, [own])
  useEffect(() => { if (previewFile) setPlaying(true) }, [previewFile])   // a freshly made preview copy replaces the poster right away

  // ---- time tracking + seeking for iframe players that have a messaging API
  useEffect(() => {
    if (mode !== 'embed' || !embed?.api || !playing) return
    const frame = frameRef.current
    const origin = embed.api === 'youtube' ? 'https://www.youtube.com' : 'https://player.vimeo.com'
    const handshake = () => {
      const w = frame?.contentWindow
      if (!w) return
      if (embed.api === 'youtube') w.postMessage(ytListen(), origin)
      else w.postMessage(JSON.stringify({ method: 'addEventListener', value: 'timeupdate' }), origin)
    }
    const onMsg = (e: MessageEvent) => {
      if (e.origin !== origin || e.source !== frame?.contentWindow) return
      let d: any = e.data
      if (typeof d === 'string') { try { d = JSON.parse(d) } catch { return } }
      if (embed.api === 'youtube' && d?.info && typeof d.info.currentTime === 'number') onTime?.(d.info.currentTime)
      if (embed.api === 'vimeo' && d?.event === 'timeupdate' && d.data) onTime?.(d.data.seconds)
      if (d?.event === 'onReady' || d?.event === 'ready') handshake()
    }
    window.addEventListener('message', onMsg)
    const timers = [300, 1200, 3000].map(ms => window.setTimeout(handshake, ms))
    return () => { window.removeEventListener('message', onMsg); timers.forEach(clearTimeout) }
  }, [mode, embed?.api, embed?.src, playing, onTime])  // eslint-disable-line react-hooks/exhaustive-deps

  useImperativeHandle(apiRef as MutableRefObject<PlayerApi | null>, () => ({
    seek: (t: number) => {
      if (mode === 'native' && videoRef.current) { videoRef.current.currentTime = t; return }
      const w = frameRef.current?.contentWindow
      if (!w || !embed?.api) return
      if (embed.api === 'youtube') w.postMessage(ytCmd('seekTo', [t, true]), 'https://www.youtube.com')
      else w.postMessage(JSON.stringify({ method: 'setCurrentTime', value: t }), 'https://player.vimeo.com')
    },
  }), [mode, embed?.api])

  const start = () => { setPlaying(true); setLoading(true) }
  const showMedia = playing && mode !== 'none'

  return <div className={`player-top ${mode === 'embed' && embed?.portrait && playing ? 'portrait' : ''}`}>
    {showMedia && mode === 'embed' && embed && <iframe ref={frameRef} key={embed.src} src={embed.src} title={v.title}
      allow="accelerometer; autoplay; encrypted-media; picture-in-picture; fullscreen" allowFullScreen onLoad={() => setLoading(false)} />}
    {showMedia && mode === 'native' && nativeSrc && (audio && own
      ? <div className="audio-wrap"><Thumb src={v.thumbnail} /><audio ref={videoRef as MutableRefObject<HTMLAudioElement | null>} controls autoPlay src={nativeSrc}
          onCanPlay={() => setLoading(false)} onTimeUpdate={e => onTime?.(e.currentTarget.currentTime)} /></div>
      : <video ref={videoRef as MutableRefObject<HTMLVideoElement | null>} key={nativeSrc} controls autoPlay={!own} playsInline preload="metadata" poster={proxied(v.thumbnail)} src={nativeSrc}
          onLoadedData={() => setLoading(false)} onPlaying={() => setLoading(false)}
          onTimeUpdate={e => onTime?.(e.currentTarget.currentTime)} onSeeked={e => onTime?.(e.currentTarget.currentTime)}
          onError={() => { setLoading(false); if (!own) setNativeFailed(true) }} />)}
    {!showMedia && <>
      <Thumb src={v.thumbnail} className="poster" />
      <span className="platform">{v.platform}</span>
      {v.duration ? <span className="duration">{fmtTime(v.duration)}</span> : null}
      {mode !== 'none'
        ? <PlayButton onClick={start} label="Play preview" />
        : <div className="player-note soft" role="status"><b>No live preview for this link</b><span>Use “Load trimmable preview” below, or just download it.</span></div>}
    </>}
    {showMedia && loading && <div className="player-loading" aria-label="Loading preview"><i /></div>}
    {fileUrl && showMedia && <span className="local-tag">Your downloaded file</span>}
    {!fileUrl && previewFile && showMedia && <span className="local-tag soft">Preview copy · low quality</span>}
  </div>
}
