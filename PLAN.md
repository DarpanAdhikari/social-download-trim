# Extract Video - Plan

A self-hosted web app: paste social-media links, see a card for each (thumbnail, title, length), then download as **MP4** or **MP3**, optionally **trimmed to a clip**.

Stack: Python 3.12, FastAPI, yt-dlp, ffmpeg (backend) - React + Vite + TypeScript + plain CSS (frontend).

## 1. User flow
1. Paste one or more links (one per line). Accepts plain, shortened (`youtu.be`, `fb.watch`, `vm.tiktok.com`), URL-encoded and base64 links.
2. `POST /api/resolve` -> metadata. UI shows a card per link.
3. Preview the source inline in the card (platform player or direct video), or open a carousel in the full-screen viewer. Trimmed ranges can be played back in the same card.
4. On a card choose format + quality, and optionally set **Start / End** to cut a clip.
5. `POST /api/jobs` -> live progress (speed / ETA, cancel) -> `GET /api/jobs/{id}/file`, saved automatically. Carousels use `POST /api/gallery-jobs` and can save selected items or a ZIP.
6. Files are deleted automatically after `EV_FILE_TTL_MIN` (default 30 min).

## 2. Formats
| Format | Options |
|---|---|
| MP4 (H.264 + AAC preferred) | 2160 / 1440 / 1080 / 720 / 480 / 360 / 240 / 144 (only those the source can reach) |
| MP3 | 128 / 192 / 320 kbps |
| Later | M4A, WAV, thumbnail image |

## 3. Trimming (clip download)
- Card has a **Trim** toggle with Start and End fields (`90`, `1:30`, `01:02:03`), **Now** buttons that take the current playhead, a range slider, and **Preview clip** for the selected range.
- The preview player is inline in the card (no dialog). Direct streams seek exactly to the range; YouTube embeds follow the range over the player API.
- Only the selected part is downloaded (yt-dlp `download_ranges`), with `force_keyframes_at_cuts` so the cut is frame-accurate.
- Works for both MP4 and MP3 (an MP3 clip = audio-only cut).
- Rules: end > start; end is capped to video length; start must be inside the video; longest clip `EV_MAX_CLIP_SEC`; whole-video ranges are treated as no trim.
- File name carries the range, e.g. `My_Video_clip_1m05s-2m05s.mp4`.
- Later: "download full and trim afterwards" using ffmpeg stream copy for instant cuts on already-downloaded files.

## 4. API
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/resolve` `{url}` | metadata + qualities |
| POST | `/api/jobs` `{url, kind, quality, start?, end?}` | start a download |
| GET | `/api/jobs/{id}` (or `/events` SSE) | progress: queued / downloading / processing / done / error |
| GET | `/api/jobs/{id}/file` | the finished file |
| POST | `/api/jobs/{id}/cancel` | cancel an active job |
| DELETE | `/api/jobs/{id}` | remove a job and its file |
| POST | `/api/gallery-jobs` `{url, selected_indices?}` | download carousel items |
| GET | `/api/gallery-jobs/{id}` | per-item progress and download links |
| GET | `/api/gallery-jobs/{id}/zip` | all finished items as a ZIP |
| GET | `/api/media?url=...` | safe preview proxy with Range support |
| GET | `/api/health` | yt-dlp + ffmpeg versions |

## 5. Safety
- Domain allow-list; short links followed hop by hop and re-checked each hop.
- Block private / loopback / link-local IPs (SSRF guard).
- No playlists; max source length, max file size, max clip length.
- Per-IP rate limit; sanitized file names; temp files cleaned on a timer.
- Private / login-only videos are not supported (no cookies by default).
- UI notice: only download content you own or have permission to use.

## 6. UI
- One input box + Paste button; multi-link with per-link resolve errors.
- Card grid: thumbnail, platform badge, title, uploader, duration, inline preview player (with clip-range playback), format + quality controls, **Trim** controls, Download button with live progress, speed/ETA, cancel and per-card errors.
- Carousel cards: stage + thumbnail strip, item selection, full-screen viewer (keyboard / swipe), per-item saving and ZIP.
- Finished downloads save automatically, with a manual "Save file" fallback.
- Recent links and theme in localStorage; responsive dark/light design.

## 7. Folder layout
```
extract-video/
  PLAN.md  README.md
  backend/
    requirements.txt
    app/
      cli.py                  # try the core without a server
      core/       config.py  security.py
      services/   resolver.py  downloader.py   (jobs.py, cleanup.py later)
      routes/     (Phase 2)
      main.py     (Phase 2)
    tests/
  frontend/       (Phase 3)
  downloads/      (temporary files, git-ignored)
```

## 8. Phases and status
| # | Phase | Status |
|---|---|---|
| 1 | Core: URL unwrap + safety, resolve, download MP4/MP3, **trim**, CLI, tests | **Done** (29 tests pass, incl. real clip cuts) |
| 2 | FastAPI app, job queue (SQLite), progress, cancel, safe media proxy, gallery jobs, TTL cleanup, rate limit | **Done** |
| 3 | React UI: cards, previews, carousel viewer, formats, **trim controls**, progress, auto-save | **Done** |
| 4 | Hardening: logging, Docker, scheduled yt-dlp update, health check | **Partial** (health endpoint, bounded worker pool, request rate limit; container and update automation remain) |
| 5 | Extras: thumbnail download, M4A/WAV, history | |

## 9. Known limits
- Platforms change often: keep yt-dlp updated (`pip install -U yt-dlp`).
- Facebook / Instagram frequently need login cookies; expect failures on those.
- Some CDNs refuse server-side requests even through the proxy; the UI then shows a placeholder but download may still fail.
- Browser download prompts can block automatic saving; use the visible "Save file" / per-item Save buttons.
