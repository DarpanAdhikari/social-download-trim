"""Download as MP4 or MP3, optionally only a clip (start..end)."""
import logging
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import yt_dlp
from yt_dlp.postprocessor import FFmpegPostProcessor
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import download_range_func, PostProcessingError

from ..core.config import settings
from ..core.security import UrlError, normalize_url


class ForceH264PP(FFmpegPostProcessor):
    """Force re-encode video to H.264 (libx264) + AAC for maximum browser compatibility."""

    def __init__(self, downloader=None):
        super().__init__(downloader)

    @PostProcessor._restrict_to(images=False)
    def run(self, info):
        filepath = info['filepath']
        self.to_screen(f'Force H.264 encoding: {filepath}')
        
        # Output to a temp file
        temp_path = filepath + '.h264.mp4'
        
        # FFmpeg args to force H.264 High Profile Level 4.0 + AAC, yuv420p for compatibility
        opts = [
            '-c:v', 'libx264', '-profile:v', 'high', '-level:v', '4.0',
            '-c:a', 'aac', '-b:a', '128k',
            '-movflags', '+faststart',
            '-pix_fmt', 'yuv420p',
            '-y',  # overwrite
        ]
        
        try:
            self.run_ffmpeg(filepath, temp_path, opts)
        except PostProcessingError as exc:
            # The merged source is already a valid MP4. Keep it when the
            # optional browser-compatibility transcode fails (common with
            # resource-heavy AV1 sources) instead of failing the download.
            Path(temp_path).unlink(missing_ok=True)
            log.warning("H.264 conversion failed; keeping downloaded MP4: %s", exc)
            info['ext'] = 'mp4'
            return [], info
        
        # Replace original with transcoded file
        import os
        os.replace(temp_path, filepath)
        
        # Update info
        info['filepath'] = filepath
        info['ext'] = 'mp4'
        return [], info

log = logging.getLogger("ev.download")
KINDS = ("mp4", "mp3")
MP4_QUALITIES = (2160, 1440, 1080, 720, 480, 360, 240, 144)
MP3_BITRATES = (128, 192, 320)
BEST_ANY = "bv*+ba/b"


class Cancelled(Exception):
    """Raised from the progress callback to stop a running download."""


@dataclass
class DownloadRequest:
    url: str
    kind: str = "mp4"                 # mp4 | mp3
    quality: int = 720                # mp4: max height (0 = best available) | mp3: kbps
    start: Optional[float] = None     # seconds, None = from the beginning
    end: Optional[float] = None       # seconds, None = to the end
    duration: Optional[float] = None  # source length if known (from resolve), used to validate the clip
    audio_language: Optional[str] = None  # preferred audio language code (e.g., 'en', 'es')


def parse_time(value) -> Optional[float]:
    """'90' | '1:30' | '01:02:03' | '1:30.5' | 90 -> seconds. '' / None -> None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, (int, float)):
        secs = float(value)
    else:
        parts = value.strip().split(":")
        if len(parts) > 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
            raise UrlError("Time must look like 90, 1:30 or 01:02:03.")
        secs = 0.0
        for p in parts:
            secs = secs * 60 + float(p)
    if secs < 0:
        raise UrlError("Time cannot be negative.")
    return secs


def validate_trim(start, end, duration) -> tuple[Optional[float], Optional[float]]:
    if start is None and end is None:
        return None, None
    s = start or 0.0
    if duration is not None:
        if s >= duration:
            raise UrlError("Start time is after the end of the video.")
        if end is not None and end > duration:
            end = duration
    if end is not None and end <= s:
        raise UrlError("End time must be after the start time.")
    length = (end if end is not None else (duration or 0)) - s
    if length and length > settings.max_clip_sec:
        raise UrlError(f"Clip is too long (max {settings.max_clip_sec // 60} minutes).")
    if s == 0 and (end is None or (duration is not None and end >= duration)):
        return None, None  # whole video, nothing to trim
    return s, end


def safe_name(title: str, kind: str, start=None, end=None) -> str:
    # Extract first 2 words, normalize: lowercase, alphanumeric only
    words = re.sub(r"[^\w\s]", "", title or "video", flags=re.UNICODE).strip().split()
    base = "_".join(w.lower() for w in words[:2]) if words else "video"
    base = base[:50]  # reasonable length limit
    
    # Add random suffix for uniqueness (6 digits)
    import random
    suffix = f"{random.randint(100000, 999999)}"
    
    clip = ""
    if start is not None or end is not None:
        f = lambda x: "end" if x is None else f"{int(x // 60)}m{int(x % 60):02d}s"
        clip = f"_clip_{f(start or 0)}-{f(end)}"
    return f"{base}_{suffix}{clip}.{kind}"


def build_opts(req: DownloadRequest, outtmpl: str, hook: Optional[Callable] = None, relaxed: bool = False) -> dict:
    """yt-dlp options for a request (pure function, easy to test). relaxed=True drops every quality/codec preference."""
    if req.kind not in KINDS:
        raise UrlError("Format must be mp4 or mp3.")
    opts: dict = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 5,
        "fragment_retries": 10,
        "extractor_retries": 3,
        "file_access_retries": 3,
        "max_filesize": settings.max_filesize_mb * 1024 * 1024,
        "restrictfilenames": True,
        "concurrent_fragment_downloads": 4,
    }
    if hook:
        opts["progress_hooks"] = [hook]

    # A language is a constraint on the selected audio stream, not a sort hint.
    # Sorting can still choose a different language when yt-dlp combines streams.
    audio_language = (req.audio_language or "").strip()
    if audio_language and not re.fullmatch(r"[a-zA-Z0-9-]{1,32}", audio_language):
        raise UrlError("Choose a valid audio language.")
    # `und` means the extractor could not identify the stream's language. It
    # must not become a strict yt-dlp language filter, which would reject it.
    if audio_language.lower() == "und":
        audio_language = ""
    # yt-dlp's format language filter is case-sensitive (YouTube reports e.g.
    # en-US), while the UI and stored language codes are commonly lowercase.
    if audio_language:
        parts = audio_language.split("-")
        audio_language = "-".join([parts[0].lower(), *(part.upper() for part in parts[1:])])
    audio_selector = f"ba[language^={audio_language}]" if audio_language else "ba"

    if req.kind == "mp4":
        h = int(req.quality)
        if relaxed or h <= 0:
            opts["format"] = f"bv+{audio_selector}" if audio_language else BEST_ANY
        else:
            # Quality means the short side, so check both dimensions for
            # portrait video. Use the same safe fallback chain on every site;
            # extractors often expose only one combined format instead of DASH.
            def chain(dim: str) -> str:
                f = f"[{dim}<={h}]"
                if audio_language:
                    return f"bv{f}+{audio_selector}"
                return f"bv*{f}+ba/b{f}"
            fallback = "" if audio_language else f"/{BEST_ANY}"
            opts["format"] = f"{chain('height')}/{chain('width')}{fallback}"
        if not audio_language:
            opts["format_sort"] = ["abr", "height", "width"]
        opts["merge_output_format"] = "mp4"
        # Force H.264 video + AAC audio for maximum browser compatibility.
        # This transcodes non-H.264 codecs (AV1, VP9, HEVC) to H.264.
        opts["postprocessors"] = [
            {"key": "ForceH264"},
        ] + (opts.get("postprocessors") or [])
    else:
        # Keep the selected language strict for MP3 as well.
        opts["format"] = audio_selector if audio_language else "bestaudio/best"
        if not audio_language:
            opts["format_sort"] = ["abr", "height", "width"]
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(int(req.quality))}]
    s, e = validate_trim(req.start, req.end, req.duration)
    if s is not None or e is not None:
        opts["download_ranges"] = download_range_func(None, [(s or 0, e if e is not None else float("inf"))])
        opts["force_keyframes_at_cuts"] = True   # frame-accurate cut points (re-encodes a few frames)
    return opts


def _friendly(msg: str) -> str:
    low = msg.lower()
    if "ffmpeg" in low and ("not found" in low or "not installed" in low or "no such file" in low):
        return "ffmpeg is not installed on this computer (needed for MP4 merging, MP3 and trimming)."
    if "larger than max-filesize" in low:
        return f"File is larger than the {settings.max_filesize_mb} MB limit. Try a lower quality or trim a clip."
    if "sign in" in low or "login" in low or "cookies" in low or "private" in low:
        return "This video needs a login or is private, so it can't be downloaded."
    if "confirm you're not a bot" in low or "not a robot" in low or "age-restricted" in low:
        return "The platform requires an authenticated session for this video."
    if "not available in your country" in low or "geo-restricted" in low or ("region" in low and "blocked" in low):
        return "This video is not available in your region."
    if "live event will begin" in low or "has not started" in low:
        return "This livestream has not started yet. Try again after it begins."
    if "403" in low or "forbidden" in low:
        return "The website refused the download (403). Update yt-dlp (pip install -U yt-dlp) and try again."
    if "429" in low or "too many requests" in low:
        return "The website is rate-limiting us. Wait a few minutes and try again."
    if "requested format is not available" in low:
        return "The platform did not expose a downloadable format for this request. Try another quality or audio/video option."
    if "timed out" in low or "connection reset" in low or "temporary failure" in low or "unable to download api page" in low:
        return "The platform connection failed temporarily. Please try again."
    if "conversion failed" in low or "postprocessing" in low:
        return "The media downloaded, but FFmpeg could not finish converting it. Try another format or quality."
    if "unavailable" in low or "removed" in low or "not available" in low:
        return "This video is unavailable (removed, region-locked or private)."
    return "Download failed: " + msg[:200]


def _is_post_live(url: str) -> bool:
    """True when a livestream just ended and YouTube is still processing it (formats are not ready yet)."""
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 10}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False, process=False) or {}
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next((e for e in info["entries"] if e), {}) or {}
        return info.get("live_status") == "post_live"
    except Exception:
        log.debug("post-live check failed for %s", url, exc_info=True)
        return False


def download(req: DownloadRequest, workdir: Path | None = None, progress: Optional[Callable[[dict], None]] = None) -> tuple[Path, str]:
    """Run the download. Returns (file_path, friendly_filename)."""
    url = normalize_url(req.url)
    if not shutil.which("ffmpeg"):
        raise UrlError("ffmpeg is not installed on this computer (needed for MP4 merging, MP3 and trimming).")
    workdir = Path(workdir or settings.download_dir)
    workdir.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:12]
    state = {"done": 0}

    def hook(d: dict):
        if not progress:
            return
        streams = len((d.get("info_dict") or {}).get("requested_formats") or []) or 1   # video + audio = 2 files
        if d["status"] == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                frac = d.get("downloaded_bytes", 0) / tot
            elif d.get("fragment_count"):
                frac = (d.get("fragment_index") or 0) / d["fragment_count"]
            else:
                frac = 0.0
            overall = (state["done"] + min(frac, 1.0)) / streams
            progress({"stage": "downloading", "pct": round(min(overall * 95, 95.0), 1), "speed": d.get("speed"), "eta": d.get("eta")})
        elif d["status"] == "finished":
            state["done"] += 1
            if state["done"] >= streams:
                progress({"stage": "processing", "pct": 96.0})

    def cleanup():
        for p in workdir.glob(f"{uid}.*"):
            p.unlink(missing_ok=True)

    def run(relaxed: bool):
        state["done"] = 0
        # Register custom post-processor for H.264 transcoding
        import yt_dlp.postprocessor
        yt_dlp.postprocessor.postprocessors.value["ForceH264PP"] = ForceH264PP
        with yt_dlp.YoutubeDL(build_opts(req, str(workdir / f"{uid}.%(ext)s"), hook, relaxed)) as ydl:
            return ydl.extract_info(url, download=True)

    try:
        try:
            info = run(False)
        except yt_dlp.utils.DownloadError as e:
            if "requested format is not available" in str(e).lower() and req.kind == "mp4":
                log.info("format not available, retrying with best available")
                cleanup()
                info = run(True)
            else:
                raise
    except Cancelled:
        cleanup()
        raise
    except yt_dlp.utils.DownloadError as e:
        cleanup()
        log.warning("download failed for %s: %s", url, e)
        if "requested format is not available" in str(e).lower() and _is_post_live(url):
            raise UrlError("This livestream just ended and YouTube is still processing it. Wait a few minutes, then try again.") from e
        raise UrlError(_friendly(str(e).replace("ERROR: ", "")))
    except Exception:
        cleanup()
        raise
    produced = sorted(workdir.glob(f"{uid}.*"))
    final = [p for p in produced if p.suffix == f".{req.kind}"]
    if not final:
        cleanup()
        raise UrlError("Download finished but no file was produced (is ffmpeg installed?).")
    for p in produced:
        if p not in final:
            p.unlink(missing_ok=True)
    s, e = validate_trim(req.start, req.end, req.duration)
    if progress:
        progress({"stage": "done", "pct": 100.0})
    return final[0], safe_name(info.get("title"), req.kind, s, e)
