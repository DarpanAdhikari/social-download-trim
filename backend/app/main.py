"""FastAPI application: resolve links, run download jobs, serve previews and files."""
import collections
import json
import logging
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import yt_dlp
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .core.config import settings
from .core.security import UrlError
from .services import gallery_jobs, jobs, media
from .services.downloader import MP3_BITRATES, MP4_QUALITIES, DownloadRequest, parse_time, validate_trim
from .services.gallery import GalleryInfo, is_gallery_url, is_photo_post, resolve_gallery
from .services.resolver import resolve
from .services.transcripts import fetch_transcript

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
log = logging.getLogger("ev.api")

# ---------------------------------------------------------------- rate limit (only the calls that start real work)
_rate_lock = threading.Lock()
_hits: dict[str, collections.deque] = collections.defaultdict(collections.deque)


def _limited(path: str, method: str) -> bool:
    if method not in ("POST", "PUT", "DELETE"):       # reads: status polling, thumbnails, event streams, files
        return False
    return path.startswith("/api/")


class RequestRateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and _limited(scope["path"], scope["method"]):
            client = scope.get("client")
            ip = client[0] if client else "unknown"
            now = time.monotonic()
            with _rate_lock:
                q = _hits[ip]
                while q and q[0] < now - 60:
                    q.popleft()
                blocked = len(q) >= settings.requests_per_minute
                if not blocked:
                    q.append(now)
            if blocked:
                await JSONResponse({"detail": "Too many requests. Please wait a minute and try again."}, status_code=429)(scope, receive, send)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_app):
    jobs.start_cleanup(gallery_jobs.cleanup)
    log.info("ffmpeg: %s | yt-dlp %s | downloads: %s", shutil.which("ffmpeg") or "NOT FOUND", yt_dlp.version.__version__, settings.download_dir)
    yield


app = FastAPI(title="Extract Video", version="1.1.0", lifespan=lifespan)
app.add_middleware(RequestRateLimitMiddleware)


class ResolveBody(BaseModel):
    url: str = Field(min_length=1, max_length=10000)


class JobBody(BaseModel):
    url: str = Field(min_length=1, max_length=10000)
    kind: str = "mp4"
    quality: int | None = None            # mp4: max height, 0 = best | mp3: kbps
    start: str | float | None = None
    end: str | float | None = None
    preview: bool = False                 # small throw-away copy used only to scrub/trim in the page (hidden from Downloads)
    audio_language: str | None = None     # preferred audio language code (e.g., 'en', 'es')


class TranscriptBody(BaseModel):
    url: str = Field(min_length=1, max_length=10000)
    language: str = Field(min_length=1, max_length=32)


class GalleryJobBody(BaseModel):
    url: str = Field(min_length=1, max_length=10000)
    selected_indices: list[int] | None = None  # 1-based; None = everything


# ---------------------------------------------------------------- health
@app.get("/api/health")
def health():
    ffmpeg = shutil.which("ffmpeg")
    version = None
    if ffmpeg:
        try:
            version = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=3).stdout.splitlines()[0]
        except Exception:
            version = "available"
    return {"status": "ok", "yt_dlp": yt_dlp.version.__version__, "ffmpeg": version}


# ---------------------------------------------------------------- resolve
def _gallery_to_dict(g: GalleryInfo) -> dict:
    return {
        "url": g.post_url, "id": g.post_id, "title": g.title,
        "thumbnail": g.items[0].display_url if g.items else None,
        "duration": None, "uploader": g.fullname or g.username, "platform": g.platform,
        "qualities": [], "audio_bitrates": [], "max_duration": settings.max_duration_sec, "too_long": False, "is_live": False, "is_upcoming": False, "live_status": None,
        "is_gallery": True, "gallery_type": g.type,
        "gallery_items": [
            {"index": i.index, "media_id": i.media_id, "url": i.url, "display_url": i.display_url, "width": i.width, "height": i.height,
             "width_original": i.width_original, "height_original": i.height_original, "is_video": i.is_video, "video_url": i.video_url}
            for i in g.items
        ],
    }


def _remember(item: dict) -> dict:
    try:
        jobs.history_add(item)
    except Exception:
        log.exception("could not save history")
    return item


def _as_gallery(link: str):
    """Carousel card, or None when the post is really one single video (those go through yt-dlp: better formats, trim, MP3)."""
    g = resolve_gallery(link)
    if len(g.items) == 1 and g.items[0].is_video:
        return None
    return _gallery_to_dict(g)


def _as_video(link: str) -> dict:
    item = dict(resolve(link))
    if item.get("platform") == "YouTube" and item.get("id"):
        item["embed_url"] = f"https://www.youtube.com/embed/{item['id']}"
    return item


def _resolve_one(link: str) -> dict:
    """Never raises: returns {"item": ...} or {"error": ..., "url": ...} so one bad link cannot break the others."""
    try:
        gallery_site = is_gallery_url(link)
        photo_first = gallery_site and _prefer_gallery(link)        # Instagram /p/ posts, TikTok /photo/ links
        if photo_first:
            try:
                g = _as_gallery(link)
                if g:
                    return {"item": _remember(g)}
            except Exception:
                log.info("gallery-dl could not read %s, trying yt-dlp", link, exc_info=True)
        try:
            return {"item": _remember(_as_video(link))}
        except Exception as video_exc:
            if gallery_site and not photo_first:                    # yt-dlp could not read it: maybe it is a photo post after all
                try:
                    g = _as_gallery(link)
                    if g:
                        return {"item": _remember(g)}
                except Exception:
                    log.info("gallery fallback failed for %s", link, exc_info=True)
            raise video_exc
    except UrlError as exc:
        return {"error": str(exc), "url": link}
    except Exception:
        log.exception("resolve failed for %s", link)
        return {"error": "Could not read this link.", "url": link}


def _prefer_gallery(link: str) -> bool:
    try:
        return is_photo_post(link)
    except Exception:
        return False


@app.post("/api/resolve")
def resolve_link(body: ResolveBody):
    lines = [x.strip() for x in body.url.splitlines() if x.strip()]
    if not lines:
        raise HTTPException(400, "Enter at least one link.")
    if len(lines) > settings.max_links_per_resolve:
        raise HTTPException(400, f"At most {settings.max_links_per_resolve} links can be resolved at once.")
    with ThreadPoolExecutor(max_workers=4) as ex:
        out = list(ex.map(_resolve_one, lines))
    items = [o["item"] for o in out if "item" in o]
    errors = [{"url": o["url"], "error": o["error"]} for o in out if "error" in o]
    if not items and errors:
        raise HTTPException(400, errors[0]["error"])
    return {"items": items, "errors": errors}


@app.post("/api/transcript")
def get_transcript(body: TranscriptBody):
    try:
        return fetch_transcript(body.url, body.language)
    except UrlError as exc:
        raise HTTPException(404, str(exc)) from exc


# ---------------------------------------------------------------- video / audio jobs
@app.post("/api/jobs", status_code=202)
def create_job(body: JobBody):
    if body.kind not in ("mp4", "mp3"):
        raise HTTPException(400, "Format must be mp4 or mp3.")
    try:
        info = resolve(body.url)
        if info.get("is_upcoming"):
            raise UrlError("This livestream has not started yet. Try again after it begins.")
        quality = body.quality if body.quality is not None else (720 if body.kind == "mp4" else 192)
        if body.kind == "mp4" and quality != 0 and quality not in MP4_QUALITIES:
            raise UrlError("That video quality is not available.")
        if body.kind == "mp3" and quality not in MP3_BITRATES:
            raise UrlError("MP3 quality must be 128, 192 or 320 kbps.")
        start, end = parse_time(body.start), parse_time(body.end)
        start, end = validate_trim(start, end, info.get("duration"))
        # Keep the full-source limit while allowing bounded clips from longer videos.
        if info.get("too_long") and start is None and end is None and not info.get("is_live"):
            raise UrlError(f"Video is longer than the {settings.max_duration_sec // 60} minute limit. Select a clip to download.")
        job = jobs.submit(DownloadRequest(info["url"], body.kind, quality, start, end, info.get("duration"), body.audio_language), info.get("title", ""),
                          {"url": body.url, "thumbnail": info.get("thumbnail"), "platform": info.get("platform"), "duration": info.get("duration")}, preview=body.preview)
        return jobs.public(job)
    except UrlError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/files")
def list_files(offset: int = 0, limit: int = 10):
    return jobs.list_files(max(offset, 0), min(max(limit, 1), 50))


@app.get("/api/history")
def list_history(offset: int = 0, limit: int = 10):
    return jobs.history_list(max(offset, 0), min(max(limit, 1), 50))


@app.delete("/api/history", status_code=204)
def delete_history(url: str):
    jobs.history_remove(url)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found or expired.")
    return jobs.public(job)


@app.get("/api/jobs/{job_id}/events")
def job_events(job_id: str):
    if not jobs.get(job_id):
        raise HTTPException(404, "Job not found or expired.")

    def stream():
        previous, beat = None, time.time()
        while True:
            row = jobs.get(job_id)
            if not row:
                break
            payload = jobs.public(row)
            if payload != previous:
                yield f"data: {json.dumps(payload)}\n\n"
                previous, beat = payload, time.time()
            elif time.time() - beat > 15:
                yield ": ping\n\n"
                beat = time.time()
            if row["status"] not in jobs.ACTIVE:
                break
            time.sleep(0.5)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/jobs/{job_id}/file")
def job_file(job_id: str, inline: bool = False):
    row = jobs.get(job_id)
    if not row:
        raise HTTPException(404, "Job not found or expired.")
    if row["status"] != "done" or not row["filepath"]:
        raise HTTPException(409, "The file is not ready yet.")
    path = Path(row["filepath"]).resolve()
    if not path.is_file() or settings.download_dir.resolve() not in path.parents:
        raise HTTPException(404, "File is no longer available.")
    return FileResponse(path, filename=row["filename"], media_type="video/mp4" if path.suffix == ".mp4" else "audio/mpeg",
                        content_disposition_type="inline" if inline else "attachment")


@app.delete("/api/jobs/{job_id}", status_code=204)
def delete_job(job_id: str):
    if not jobs.remove(job_id):
        raise HTTPException(404, "Job not found or expired.")


@app.post("/api/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: str):
    if not jobs.cancel(job_id):
        raise HTTPException(409, "Nothing to cancel.")
    return {"ok": True}


# ---------------------------------------------------------------- previews (images / video through a safe proxy)
@app.get("/api/media")
def media_proxy(request: Request, u: str):
    return media.proxy_response(u, request.headers.get("range"))


# ---------------------------------------------------------------- carousels / photo posts
@app.post("/api/gallery-jobs", status_code=202)
def create_gallery_job(body: GalleryJobBody):
    try:
        g = resolve_gallery(body.url)
    except UrlError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        log.warning("gallery resolve failed: %s", exc, exc_info=True)
        raise HTTPException(400, "Could not read this post.") from exc
    items = g.items
    if body.selected_indices:
        items = [i for i in g.items if i.index in set(body.selected_indices)]
    if not items:
        raise HTTPException(400, "No items selected for download.")
    return gallery_jobs.create(g, items)


@app.get("/api/gallery-jobs/{job_id}")
def gallery_job_status(job_id: str):
    j = gallery_jobs.get(job_id)
    if not j:
        raise HTTPException(404, "Gallery job not found or expired.")
    return j


@app.get("/api/gallery-jobs/{job_id}/events")
def gallery_job_events(job_id: str):
    if not gallery_jobs.get(job_id):
        raise HTTPException(404, "Gallery job not found or expired.")

    def stream():
        previous, beat = None, time.time()
        while True:
            j = gallery_jobs.get(job_id)
            if not j:
                break
            if j != previous:
                yield f"data: {json.dumps(j)}\n\n"
                previous, beat = j, time.time()
            elif time.time() - beat > 15:
                yield ": ping\n\n"
                beat = time.time()
            if j["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.5)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/gallery-jobs/{job_id}/file/{item_index}")
def gallery_job_file(job_id: str, item_index: int):
    f = gallery_jobs.item_file(job_id, item_index)
    if not f:
        raise HTTPException(404, "File not available.")
    return FileResponse(f[0], filename=f[1])


@app.api_route("/api/gallery-jobs/{job_id}/zip", methods=["GET", "POST"])
def gallery_job_zip(job_id: str):
    z = gallery_jobs.zip_file(job_id)
    if not z:
        raise HTTPException(409, "Gallery download is not complete.")
    return FileResponse(z[0], filename=z[1], media_type="application/zip")


@app.post("/api/gallery-jobs/{job_id}/cancel", status_code=202)
def cancel_gallery_job(job_id: str):
    if not gallery_jobs.cancel(job_id):
        raise HTTPException(409, "Nothing to cancel.")
    return {"ok": True}


# Serve a built frontend when present; API-only installations remain useful.
_static = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _static.is_dir():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=_static, html=True), name="frontend")
