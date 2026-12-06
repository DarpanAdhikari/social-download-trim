"""Carousel / photo-post downloads: every item is fetched in a background thread; results are kept in memory + on disk until the TTL."""
import logging
import re
import shutil
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from ..core.config import settings
from ..core.security import UrlError
from . import media

log = logging.getLogger("ev.gallery")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ev-gallery")
_lock = threading.RLock()
_jobs: dict[str, dict] = {}
_cancel: set[str] = set()


def _root() -> Path:
    return Path(settings.download_dir) / "galleries"


def _public(j: dict) -> dict:
    out = {k: v for k, v in j.items() if k not in ("items", "dir")}
    out["items"] = [{k: v for k, v in it.items() if k != "filepath"} for it in j["items"]]
    out["zip_url"] = f"/api/gallery-jobs/{j['id']}/zip" if j["status"] == "done" and j["ok_items"] > 1 else None
    return out


def _set(j: dict, **kw):
    with _lock:
        j.update(kw, updated=time.time())


def create(gallery, items) -> dict:
    jid = uuid.uuid4().hex
    now = time.time()
    j = {
        "id": jid, "status": "queued", "stage": "queued", "pct": 0.0, "error": None,
        "title": gallery.title, "platform": gallery.platform, "total_items": len(items), "completed_items": 0, "ok_items": 0,
        "items": [{"index": it.index, "media_id": it.media_id, "is_video": it.is_video, "status": "pending", "filename": None, "size": None, "error": None, "filepath": None,
                   "_url": (it.video_url or it.url) if it.is_video else it.url} for it in items],
        "created": now, "updated": now, "dir": str(_root() / jid), "shortcode": re.sub(r"[^\w.-]", "_", str(gallery.shortcode or gallery.post_id or "post"))[:40],
    }
    with _lock:
        _jobs[jid] = j
    _pool.submit(_run, jid)
    return _public(j)


def _run(jid: str):
    j = _jobs.get(jid)
    if not j:
        return
    if jid in _cancel:
        _set(j, status="cancelled", stage="cancelled")
        return
    d = Path(j["dir"])
    d.mkdir(parents=True, exist_ok=True)
    _set(j, status="downloading", stage="downloading")
    total = len(j["items"])
    for n, it in enumerate(j["items"]):
        if jid in _cancel:
            _set(j, status="cancelled", stage="cancelled")
            return
        _set(j, stage=f"item {n + 1} of {total}", pct=round(n / total * 100, 1))
        it["status"] = "downloading"
        try:
            path = media.fetch_to_file(it["_url"], d / f"{j['shortcode']}_{it['index']:02d}", it["is_video"], lambda: jid in _cancel)
            it.update(status="done", filepath=str(path), filename=path.name, size=path.stat().st_size)
            j["ok_items"] += 1
        except Exception as e:  # one broken item must not stop the others
            log.warning("gallery item %s failed: %s", it["index"], e)
            it.update(status="error", error=str(e)[:160] if isinstance(e, UrlError) else "Could not download this item.")
        j["completed_items"] = n + 1
        _set(j, pct=round((n + 1) / total * 100, 1))
    if jid in _cancel:
        _set(j, status="cancelled", stage="cancelled")
    elif j["ok_items"] == 0:
        _set(j, status="error", stage="error", error="None of the items could be downloaded.", finished=time.time())
    else:
        _set(j, status="done", stage="done", pct=100.0, finished=time.time())
    _cancel.discard(jid)


def get(jid: str) -> Optional[dict]:
    j = _jobs.get(jid)
    return _public(j) if j else None


def cancel(jid: str) -> bool:
    j = _jobs.get(jid)
    if not j or j["status"] in ("done", "error", "cancelled"):
        return False
    _cancel.add(jid)
    return True


def remove(jid: str) -> bool:
    j = _jobs.pop(jid, None)
    if not j:
        return False
    _cancel.add(jid)
    shutil.rmtree(j["dir"], ignore_errors=True)
    return True


def item_file(jid: str, index: int) -> Optional[tuple[Path, str]]:
    j = _jobs.get(jid)
    if not j:
        return None
    for it in j["items"]:
        if it["index"] == index and it.get("filepath") and Path(it["filepath"]).is_file():
            return Path(it["filepath"]), it["filename"]
    return None


def zip_file(jid: str) -> Optional[tuple[Path, str]]:
    j = _jobs.get(jid)
    if not j or j["status"] != "done":
        return None
    out = Path(j["dir"]) / "all.zip"
    if not out.exists():
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:   # photos / mp4 are already compressed
            for it in j["items"]:
                if it.get("filepath") and Path(it["filepath"]).is_file():
                    z.write(it["filepath"], it["filename"])
    name = re.sub(r"[^\w\s.-]", "", j["title"] or "gallery").strip().replace(" ", "_")[:50] or "gallery"
    return out, f"{name}.zip"


def cleanup(ttl_sec: float):
    now = time.time()
    for jid, j in list(_jobs.items()):
        if j["status"] in ("done", "error", "cancelled") and now - j["updated"] > ttl_sec:
            remove(jid)
    root = _root()
    if root.is_dir():                                  # folders from earlier runs / crashes
        for p in root.iterdir():
            if p.is_dir() and p.name not in _jobs and now - p.stat().st_mtime > ttl_sec + 600:
                shutil.rmtree(p, ignore_errors=True)
