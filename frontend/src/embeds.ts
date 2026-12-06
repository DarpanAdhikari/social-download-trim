import type { Resolved } from './types'

export type EmbedInfo = {
  src: string
  /** which iframe messaging API can report the current time / seek (null = the site gives us no timeline) */
  api: 'youtube' | 'vimeo' | null
  portrait?: boolean
  name: string
}

const host = (u: string) => { try { return new URL(u).hostname.toLowerCase() } catch { return '' } }
const path = (u: string) => { try { return new URL(u).pathname } catch { return '' } }
const isHost = (h: string, d: string) => h === d || h.endsWith('.' + d)

/** The site's own embeddable player for a link, or null if that site has none we can use. */
export function embedFor(v: Pick<Resolved, 'url' | 'id' | 'platform'>): EmbedInfo | null {
  const h = host(v.url), p = path(v.url)
  const origin = typeof location !== 'undefined' ? encodeURIComponent(location.origin) : ''
  if (isHost(h, 'youtube.com') || isHost(h, 'youtu.be')) {
    const id = v.id || (isHost(h, 'youtu.be') ? p.slice(1) : new URL(v.url).searchParams.get('v') || p.split('/').pop() || '')
    return id ? { src: `https://www.youtube.com/embed/${id}?enablejsapi=1&rel=0&playsinline=1&origin=${origin}`, api: 'youtube', name: 'YouTube' } : null
  }
  if (isHost(h, 'vimeo.com')) {
    const id = p.split('/').filter(Boolean).reverse().find(x => /^\d+$/.test(x))
    return id ? { src: `https://player.vimeo.com/video/${id}?api=1`, api: 'vimeo', name: 'Vimeo' } : null
  }
  if (isHost(h, 'facebook.com') || isHost(h, 'fb.watch') || isHost(h, 'fb.com')) {
    return { src: `https://www.facebook.com/plugins/video.php?href=${encodeURIComponent(v.url)}&show_text=false&autoplay=false`, api: null, name: 'Facebook' }
  }
  if (isHost(h, 'tiktok.com')) {
    const m = p.match(/\/video\/(\d+)/)
    return m ? { src: `https://www.tiktok.com/embed/v2/${m[1]}`, api: null, portrait: true, name: 'TikTok' } : null
  }
  if (isHost(h, 'instagram.com')) {
    const m = p.match(/\/(reel|reels|p|tv)\/([\w-]+)/)
    return m ? { src: `https://www.instagram.com/${m[1] === 'reels' ? 'reel' : m[1]}/${m[2]}/embed/`, api: null, portrait: true, name: 'Instagram' } : null
  }
  if (isHost(h, 'twitter.com') || isHost(h, 'x.com')) {
    const m = p.match(/\/status\/(\d+)/)
    return m ? { src: `https://platform.twitter.com/embed/Tweet.html?id=${m[1]}&dnt=true`, api: null, portrait: true, name: 'X' } : null
  }
  if (isHost(h, 'dailymotion.com') || isHost(h, 'dai.ly')) {
    const m = p.match(/\/(?:video\/)?([a-z0-9]+)$/i)
    return m ? { src: `https://www.dailymotion.com/embed/video/${m[1]}`, api: null, name: 'Dailymotion' } : null
  }
  return null
}

/** Helpers for the two embed APIs that can report time. */
export const ytCmd = (func: string, args: unknown[] = []) => JSON.stringify({ event: 'command', func, args, id: 1, channel: 'widget' })
export const ytListen = () => JSON.stringify({ event: 'listening', id: 1, channel: 'widget' })
