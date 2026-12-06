"""Fetch remote images / videos safely.

* `proxy_response`  - streams a remote image/video to the browser (so previews work even when a social CDN blocks hot-linking,
                      and the browser never talks to unknown hosts). Supports Range requests so <video> can seek.
* `fetch_to_file`   - download one remote file to disk (used for carousel items).
Both refuse private / internal addresses and re-check every redirect hop.
"""
import logging
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from ..core import security
from ..core.security import UrlError

log = logging.getLogger("ev.media")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
OK_TYPES = ("image/", "video/", "audio/")
MAX_BYTES = 500 * 1024 * 1024
EXT = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif", "image/avif": ".avif",
       "image/heic": ".heic", "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov"}


def _referer(host: str) -> Optional[str]:
    h = host.lower()
    if "tiktok" in h or "muscdn" in h:
        return "https://www.tiktok.com/"
    if "instagram" in h:
        return "https://www.instagram.com/"
    if "fbcdn" in h or "facebook" in h or "fb." in h:
        return "https://www.facebook.com/"
    return None


def _open(url: str, range_header: Optional[str] = None, max_hops: int = 4) -> tuple[httpx.Client, httpx.Response]:
    cur = url
    for _ in range(max_hops):
        p = urlparse(cur)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise UrlError("Bad media address.")
        security.assert_public_host(p.hostname)
        headers = {"User-Agent": UA, "Accept": "*/*"}
        ref = _referer(p.hostname)
        if ref:
            headers["Referer"] = ref
        if range_header:
            headers["Range"] = range_header
        client = httpx.Client(timeout=httpx.Timeout(15.0, read=30.0), follow_redirects=False)
        try:
            resp = client.send(client.build_request("GET", cur, headers=headers), stream=True)
        except Exception:
            client.close()
            raise
        if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
            nxt = urljoin(cur, resp.headers["location"])
            resp.close()
            client.close()
            cur = nxt
            continue
        return client, resp
    raise UrlError("Too many redirects.")


def proxy_response(url: str, range_header: Optional[str] = None) -> StreamingResponse:
    try:
        client, resp = _open(url, range_header)
    except UrlError as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError as e:
        log.info("media proxy failed for %s: %s", url[:120], e)
        raise HTTPException(502, "Could not load the preview.")
    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()

    def close():
        resp.close()
        client.close()

    if resp.status_code >= 400 or not ctype.startswith(OK_TYPES):
        close()
        raise HTTPException(502 if resp.status_code >= 400 else 415, "The source did not return an image or video.")
    headers = {"Cache-Control": "public, max-age=3600"}
    for k in ("content-length", "content-range", "accept-ranges", "content-encoding"):
        if resp.headers.get(k):
            headers[k] = resp.headers[k]
    headers.setdefault("accept-ranges", "bytes")
    return StreamingResponse(resp.iter_raw(65536), status_code=resp.status_code, media_type=ctype, headers=headers, background=BackgroundTask(close))


def fetch_to_file(url: str, dest_no_ext: Path, is_video: bool = False, cancelled: Optional[Callable[[], bool]] = None) -> Path:
    """Download `url` to `dest_no_ext` + a suitable extension. Returns the final path."""
    client, resp = _open(url)
    try:
        if resp.status_code >= 400:
            raise UrlError(f"The site refused the file (HTTP {resp.status_code}).")
        ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        ext = EXT.get(ctype) or Path(urlparse(url).path).suffix.lower() or (".mp4" if is_video else ".jpg")
        if len(ext) > 6:
            ext = ".mp4" if is_video else ".jpg"
        path = dest_no_ext.with_suffix(ext)
        tmp = path.with_suffix(path.suffix + ".part")
        total = 0
        try:
            with open(tmp, "wb") as f:
                for chunk in resp.iter_raw(65536):
                    if cancelled and cancelled():
                        raise UrlError("Cancelled.")
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise UrlError("File is too large.")
                    f.write(chunk)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return path
    finally:
        resp.close()
        client.close()
