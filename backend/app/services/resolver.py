"""Read a link's metadata (title, thumbnail, duration, available qualities) without downloading anything."""
import time
from typing import Any

import yt_dlp

from ..core.config import settings
from ..core.security import UrlError, normalize_url
from .transcripts import caption_tracks

_cache: dict[str, tuple[float, dict]] = {}
STD_HEIGHTS = (2160, 1440, 1080, 720, 480, 360, 240, 144)


def _audio_tracks(info: dict) -> list[dict[str, Any]]:
    """Return available audio-only tracks with language info."""
    tracks: dict[str, dict[str, Any]] = {}
    for f in info.get("formats", []):
        # Only consider audio-only formats (no video)
        if f.get("vcodec") not in (None, "none"):
            continue
        if f.get("acodec") in (None, "none"):
            continue
        lang = f.get("language") or f.get("alang") or "und"
        # Normalize language code
        lang = lang.lower()
        # Prefer higher bitrate for the same language
        abr = f.get("abr") or 0
        if lang not in tracks or abr > tracks[lang].get("abr", 0):
            tracks[lang] = {
                "code": lang,
                "label": lang.upper(),
                "abr": abr,
                "acodec": f.get("acodec"),
                "ext": f.get("ext"),
                "format_id": f.get("format_id"),
            }
    # Sort: prefer english first, then by bitrate desc
    return sorted(tracks.values(), key=lambda t: (t["code"] != "en", -t.get("abr", 0)))[:50]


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
    live_status = info.get("live_status") or ("is_live" if info.get("is_live") else None)
    is_live = bool(info.get("is_live")) or live_status == "is_live"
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
        "is_live": is_live,
        "is_upcoming": live_status == "is_upcoming",
        "live_status": live_status,
        "preview_url": _preview_url(info),
        "transcript_languages": caption_tracks(info),
        "audio_tracks": _audio_tracks(info),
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
        low = msg.lower()
        if any(term in low for term in ("login", "private", "cookies", "sign in", "confirm you're not a bot", "age-restricted")):
            raise UrlError("This video is private or needs a login, so it can't be fetched.")
        if "live event will begin" in low or "has not started" in low:
            raise UrlError("This livestream has not started yet. Try again after it begins.")
        if "429" in low or "too many requests" in low:
            raise UrlError("The platform is rate-limiting requests. Wait a few minutes and try again.")
        if "not available in your country" in low or "geo-restricted" in low:
            raise UrlError("This video is not available in your region.")
        _cache.pop(url, None)
        raise UrlError("Could not read this link right now. It may be unavailable or require access.")
    except Exception as e:
        _cache.pop(url, None)
        raise UrlError("Could not read this link right now. Check your connection and try again.") from e
    data = _shape(info, url)
    # Live status changes quickly; never reuse cached metadata for live events.
    if not data["is_live"] and not data["is_upcoming"]:
        _cache[url] = (time.time(), data)
    return data
