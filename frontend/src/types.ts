export type GalleryItem = {
  index: number; media_id: string; url: string; display_url: string
  width: number; height: number; is_video: boolean; video_url?: string | null
}
export type AudioTrack = { code: string; label: string; abr: number; acodec: string; ext: string; format_id: string }
export type Resolved = {
  url: string; id?: string; title: string; thumbnail?: string | null; duration?: number | null
  uploader?: string | null; platform: string; qualities: number[]; audio_bitrates: number[]
  too_long?: boolean; is_live?: boolean; is_upcoming?: boolean; live_status?: string | null; embed_url?: string; preview_url?: string | null; used?: number
  transcript_languages?: TranscriptLanguage[]
  audio_tracks?: AudioTrack[]
  is_gallery?: boolean; gallery_type?: string; gallery_items?: GalleryItem[]
}
export type TranscriptLanguage = { code: string; label: string; automatic: boolean }
export type TranscriptSegment = { start: number | null; end: number | null; text: string }
export type Transcript = { language: string; automatic: boolean; segments: TranscriptSegment[] }
export type Job = {
  id: string; status: 'queued' | 'downloading' | 'processing' | 'done' | 'error' | 'cancelled'; stage: string; pct: number
  speed?: number | null; eta?: number | null; error?: string | null; filename?: string | null; size?: number | null
  kind?: string | null; title?: string | null; download_url?: string | null
  source_url?: string | null; thumbnail?: string | null; platform?: string | null; duration?: number | null; expires?: number | null; updated?: number; preview?: number | null
}
export type Page<T> = { total: number; items: T[] }
export type GalleryJobItem = {
  index: number; media_id: string; is_video: boolean; status: 'pending' | 'downloading' | 'done' | 'error'
  filename?: string | null; size?: number | null; error?: string | null
}
export type GalleryJob = {
  id: string; status: 'queued' | 'downloading' | 'done' | 'error' | 'cancelled'; stage: string; pct: number; error?: string | null
  title: string; platform: string; total_items: number; completed_items: number; ok_items: number
  items: GalleryJobItem[]; zip_url?: string | null
}
