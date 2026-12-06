"""Read a link's metadata (title, thumbnail, duration, available qualities) without downloading anything."""
import time
from typing import Any

import yt_dlp

from ..core.config import settings
from ..core.security import UrlError, normalize_url

_cache: dict[str, tuple[float, dict]] = {}
STD_HEIGHTS = (2160, 1440, 1080, 720, 480, 360, 240, 144)


def _qualities(info: dict) -> list[int]:
    """Standard heights the source can reach (a 1080p source -> 1080, 720, 480, 360, 240, 144)."""
    # quality = the SHORT side, so a 1080x1920 TikTok counts as 1080p and a 1920x1080 video also as 1080p
    hs = []
    for f in info.get("formats", []):
        if f.get("vcodec") in (None, "none"):
            continue
        w, h = f.get("width"), f.get("height")
        side = min(w, h) if (w and h) else (h or w)
        if side:
            hs.append(side)
    top = max(hs) if hs else 0
    return [h for h in STD_HEIGHTS if h <= top + 8] or ([360] if info.get("url") else [])


def _preview_url(info: dict):
    """A directly playable file (video+audio in one, plain http) for in-page preview; HLS/DASH can't be played through the proxy."""
    cands = [f for f in info.get("formats", []) if f.get("url") and f.get("vcodec") not in (None, "none") and f.get("acodec") not in (None, "none")
             and f.get("protocol") in ("https", "http") and f.get("ext") in ("mp4", "webm", "mov")]
    if not cands and info.get("url") and info.get("protocol") in ("https", "http") and info.get("vcodec") != "none" and info.get("ext") in ("mp4", "webm", "mov"):
        return info["url"]
    if not cands:
        return None
    small = [f for f in cands if (f.get("height") or 0) <= 720] or cands
    return max(small, key=lambda f: (f.get("height") or 0, f.get("tbr") or 0))["url"]


def _shape(info: dict, url: str) -> dict[str, Any]:
    if info.get("_type") == "playlist" and info.get("entries"):
        entries = [e for e in info["entries"] if e]
        if entries:
            info = entries[0]
    duration = info.get("duration")
    platform = (info.get("extractor_key") or "web").replace("Youtube", "YouTube").replace("Tiktok", "TikTok")
    return {
        "url": url,
        "id": info.get("id"),
        "title": info.get("title") or "Untitled",
        "thumbnail": info.get("thumbnail") or (info.get("thumbnails") or [{}])[-1].get("url"),
        "duration": duration,
        "uploader": info.get("uploader") or info.get("channel"),
        "platform": platform,
        "embed_url": f"https://www.youtube.com/embed/{info['id']}" if platform == "YouTube" and info.get("id") else None,
        "qualities": _qualities(info),
        "audio_bitrates": [128, 192, 320],
        "max_duration": settings.max_duration_sec,
        "too_long": bool(duration and duration > settings.max_duration_sec),
        "is_live": bool(info.get("is_live")),
        "preview_url": _preview_url(info),
    }


def resolve(raw_url: str) -> dict[str, Any]:
    url = normalize_url(raw_url)
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < settings.resolve_cache_sec:
        return hit[1]
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "socket_timeout": 15, "extract_flat": False}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if "login" in msg.lower() or "private" in msg.lower() or "cookies" in msg.lower():
            raise UrlError("This video is private or needs a login, so it can't be fetched.")
        raise UrlError("Could not read this link. Check that the video is public.")
    data = _shape(info, url)
    _cache[url] = (time.time(), data)
    return data
